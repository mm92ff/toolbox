"""Background file moves with exclusive destinations and cancellable copies."""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6 import QtCore


class MoveCancelled(Exception):
    pass


@dataclass(frozen=True)
class MoveProgress:
    completed: int
    total: int
    name: str
    bytes_done: int = 0
    bytes_total: int = 0
    phase: str = "Verschieben"


@dataclass
class MoveResult:
    moved: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    cancelled: bool = False


def _check_cancel(cancelled: threading.Event) -> None:
    if cancelled.is_set():
        raise MoveCancelled()


def _rename_noreplace(source: Path, destination: Path) -> None:
    """Atomically rename without replacing a competing destination."""
    if sys.platform == "win32":
        os.rename(source, destination)  # Windows rename never replaces a target.
        return
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, "renameat2", None)
        if rename is not None:
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1) == 0:
                return
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(destination))
    raise OSError(errno.ENOTSUP, "Exclusive rename is unavailable")


def _signature(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def _scan_tree(source: Path, cancelled: threading.Event) -> dict[Path, tuple]:
    manifest = {}
    pending = [source]
    while pending:
        _check_cancel(cancelled)
        path = pending.pop()
        info = path.lstat()
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            raise OSError(f"Nicht unterstützter Dateityp: {path.name}")
        manifest[path.relative_to(source)] = _signature(info)
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as entries:
                for entry in entries:
                    _check_cancel(cancelled)
                    pending.append(Path(entry.path))
    return manifest


def _copy_tree(
    source: Path, destination: Path, manifest: dict[Path, tuple],
    cancelled: threading.Event, progress: Callable[[int, int], None],
    *, created: dict[Path, os.stat_result] | None = None,
) -> None:
    total = sum(signature[3] for signature in manifest.values() if stat.S_ISREG(signature[2]))
    done = 0
    directories = []
    for relative, signature in sorted(manifest.items(), key=lambda item: len(item[0].parts)):
        _check_cancel(cancelled)
        src, dst = source / relative, destination / relative
        if created is not None and relative.parts and not _copy_entry_matches(dst.parent, created[dst.parent]):
            raise OSError(f"Zielordner wurde verändert: {dst.parent}")
        mode = signature[2]
        if stat.S_ISDIR(mode):
            dst.mkdir()
            if created is not None:
                created[dst] = dst.lstat()
            directories.append((src, dst))
        elif stat.S_ISLNK(mode):
            os.symlink(os.readlink(src), dst, target_is_directory=src.is_dir())
            if created is not None:
                created[dst] = dst.lstat()
            shutil.copystat(src, dst, follow_symlinks=False)
            if created is not None:
                created[dst] = dst.lstat()
        else:
            with src.open("rb") as reader, dst.open("xb") as writer:
                if created is not None:
                    created[dst] = os.fstat(writer.fileno())
                while True:
                    _check_cancel(cancelled)
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    if created is None:
                        writer.write(chunk)
                    else:
                        if not _copy_entry_matches(dst, created[dst]):
                            raise OSError(f"Zieldatei wurde verändert: {dst}")
                        try:
                            writer.write(chunk)
                            writer.flush()
                        finally:
                            created[dst] = os.fstat(writer.fileno())
                    done += len(chunk)
                    progress(done, total)
                writer.flush()
                os.fsync(writer.fileno())
                if created is not None and not _copy_entry_matches(dst, created[dst]):
                    raise OSError(f"Zieldatei wurde verändert: {dst}")
                shutil.copystat(src, dst)
                if created is not None:
                    created[dst] = os.fstat(writer.fileno())
    for src, dst in reversed(directories):
        _check_cancel(cancelled)
        if created is not None and not _copy_entry_matches(dst, created[dst]):
            raise OSError(f"Zielordner wurde verändert: {dst}")
        shutil.copystat(src, dst)
        if created is not None:
            created[dst] = dst.lstat()


def _copy_entry_matches(path: Path, expected: os.stat_result) -> bool:
    try:
        current = path.lstat()
    except OSError:
        return False
    if not os.path.samestat(current, expected) or current.st_mode != expected.st_mode:
        return False
    return stat.S_ISDIR(current.st_mode) or (
        _signature(current) == _signature(expected) and current.st_ctime_ns == expected.st_ctime_ns
    )


def _remove_unfinished_copy(created: dict[Path, os.stat_result]) -> list[Path]:
    # Only remove entries we created that still match. In particular, rmdir
    # leaves a directory in place if another process added a child to it.
    remaining = []
    for path, info in reversed(created.items()):
        try:
            if any(
                parent in created and not _copy_entry_matches(parent, created[parent])
                for parent in path.parents
            ):
                remaining.append(path)
            elif _copy_entry_matches(path, info):
                if stat.S_ISDIR(info.st_mode):
                    path.rmdir()
                else:
                    path.unlink()
            elif os.path.lexists(path):
                remaining.append(path)
        except OSError:
            remaining.append(path)
    return remaining


def _remove_copied_source(source: Path, manifest: dict[Path, tuple]) -> None:
    # Delete only entries that were copied. A new file added while a directory
    # move is finishing must remain at the source, never be swept up by rmtree.
    for relative, expected in sorted(manifest.items(), key=lambda item: len(item[0].parts), reverse=True):
        path = source / relative
        actual = _signature(path.lstat())
        if stat.S_ISDIR(expected[2]):
            if actual[:3] != expected[:3]:
                raise OSError(f"Quellordner wurde verändert: {path}")
            path.rmdir()
        else:
            if actual != expected:
                raise OSError(f"Quelldatei wurde verändert: {path}")
            path.unlink()


def _cleanup_stage(stage: Path) -> None:
    # Copied read-only directory permissions must not prevent removing our
    # private, unfinished staging data. Never follow copied symlinks here.
    for root, _directories, _files in os.walk(stage, followlinks=False):
        try:
            os.chmod(root, os.stat(root, follow_symlinks=False).st_mode | stat.S_IRWXU)
        except OSError:
            pass
    shutil.rmtree(stage, ignore_errors=True)


def _candidate(source: Path, target: Path, number: int) -> Path:
    if number == 1:
        return target / source.name
    is_directory = source.is_dir() and not source.is_symlink()
    suffix = "" if is_directory else source.suffix
    stem = source.name[:-len(suffix)] if suffix else source.name
    return target / f"{stem} ({number}){suffix}"


def _publish(source: Path, target: Path, original: Path, cancelled: threading.Event) -> Path:
    """Publish a completed copy or same-filesystem move without any overwrite."""
    for number in range(1, 100001):
        _check_cancel(cancelled)
        destination = _candidate(original, target, number)
        try:
            _rename_noreplace(source, destination)
            return destination
        except FileExistsError:
            continue
    raise OSError("Kein freier Zielname verfügbar.")


def _publish_copy(
    payload: Path, target: Path, original: Path, cancelled: threading.Event,
    progress: Callable[[int, int], None],
) -> Path:
    # Filesystems without exclusive rename still support exclusive creation.
    manifest = _scan_tree(payload, cancelled)
    for number in range(1, 100001):
        _check_cancel(cancelled)
        destination = _candidate(original, target, number)
        created: dict[Path, os.stat_result] = {}
        try:
            if payload.is_symlink():
                os.symlink(os.readlink(payload), destination, target_is_directory=original.is_dir())
            else:
                _copy_tree(payload, destination, manifest, cancelled, progress, created=created)
                if any(not _copy_entry_matches(path, info) for path, info in created.items()):
                    raise OSError(f"Ziel wurde während der Übertragung verändert: {destination}")
                _check_cancel(cancelled)
        except (OSError, MoveCancelled) as error:
            if isinstance(error, FileExistsError) and not created:
                continue
            remaining = _remove_unfinished_copy(created)
            if remaining:
                raise OSError(
                    f"Kopie unter {destination} konnte nicht vollständig aufgeräumt werden "
                    f"({remaining[0]}); Original bleibt erhalten. {error}"
                ) from error
            raise
        return destination
    raise OSError("Kein freier Zielname verfügbar.")


def _move_one(
    source: Path, target: Path, cancelled: threading.Event,
    progress: Callable[[int, int], None],
) -> Path:
    try:
        return _publish(source, target, source, cancelled)
    except OSError as exc:
        if exc.errno not in {errno.EXDEV, errno.ENOSYS, errno.ENOTSUP, errno.EINVAL}:
            raise
    # Copy into an exclusive hidden staging directory on the destination disk.
    # An incomplete copy is never mistaken for a completed move.
    stage = Path(tempfile.mkdtemp(prefix=".toolbox-move-", dir=target))
    try:
        manifest = _scan_tree(source, cancelled)
        payload = stage / "payload"
        _copy_tree(source, payload, manifest, cancelled, progress)
        if _scan_tree(source, cancelled) != manifest:
            raise OSError("Die Quelle wurde während des Kopierens verändert; Original bleibt erhalten.")
        _check_cancel(cancelled)
        try:
            published = _publish(payload, target, source, cancelled)
        except OSError as exc:
            if exc.errno not in {errno.ENOSYS, errno.ENOTSUP, errno.EINVAL}:
                raise
            published = _publish_copy(payload, target, source, cancelled, progress)
        if _scan_tree(source, threading.Event()) != manifest:
            raise OSError(f"Quelle wurde verändert. Kopie unter {published}; Original bleibt erhalten.")
        # Once publication is complete, finish this item even if cancellation
        # arrives during removal. A complete destination now holds all data.
        try:
            _remove_copied_source(source, manifest)
        except OSError as exc:
            raise OSError(
                f"Vollständige Kopie liegt unter {published}; Quelle konnte nicht vollständig entfernt werden: {exc}"
            ) from exc
        return published
    finally:
        # Only our staging data is cleaned up. A published destination is kept
        # even if removing the original failed.
        _cleanup_stage(stage)


def move_paths(
    raw_paths: list[str], raw_target: str, *, cancelled: threading.Event | None = None,
    progress: Callable[[MoveProgress], None] | None = None,
) -> MoveResult:
    cancel = cancelled or threading.Event()
    result = MoveResult()
    if cancel.is_set():
        result.cancelled = True
        return result
    if not raw_target:
        result.errors.append((raw_target, "Kein Zielordner angegeben."))
        return result
    target = Path(os.path.abspath(raw_target))
    if not target.is_dir():
        result.errors.append((raw_target, "Zielordner ist nicht verfügbar."))
        return result
    paths = list(dict.fromkeys(os.path.abspath(path) for path in raw_paths if path))
    directories = []
    for path in paths:
        if cancel.is_set():
            result.cancelled = True
            return result
        try:
            if stat.S_ISDIR(Path(path).lstat().st_mode):
                directories.append(Path(path))
        except OSError:
            pass  # The per-item pass below reports inaccessible/missing paths.
    sources = []
    for text in paths:
        path = Path(text)
        if any(path != parent and path.is_relative_to(parent) for parent in directories):
            result.skipped.append(text)
        else:
            sources.append(path)
    for position, source in enumerate(sources):
        try:
            _check_cancel(cancel)
            info = source.lstat()
            if source.parent.resolve() == target.resolve():
                result.skipped.append(str(source))
                continue
            if stat.S_ISDIR(info.st_mode) and target.resolve().is_relative_to(source.resolve()):
                raise OSError("Ein Ordner kann nicht in sich selbst oder einen Unterordner verschoben werden.")
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                raise OSError("Nicht unterstützter Dateityp.")
            if progress is not None:
                progress(MoveProgress(position, len(sources), source.name))
            last_update = 0.0

            def copying(done: int, total: int) -> None:
                nonlocal last_update
                now = time.monotonic()
                if progress is not None and (now - last_update >= 0.05 or done == total):
                    last_update = now
                    progress(MoveProgress(position, len(sources), source.name, done, total, "Kopieren"))

            destination = _move_one(source, target, cancel, copying)
            result.moved.append((str(source), str(destination)))
        except MoveCancelled:
            result.cancelled = True
            break
        except (OSError, ValueError, RuntimeError) as exc:
            result.errors.append((str(source), str(exc)))
            if cancel.is_set():
                result.cancelled = True
                break
        finally:
            if progress is not None:
                progress(MoveProgress(position + 1, len(sources), source.name))
    return result


class _MoveSignals(QtCore.QObject):
    progress = QtCore.Signal(str, object)
    finished = QtCore.Signal(str, object)


def rename_path(
    path: str, name: str, *, expected: os.stat_result | None = None,
    cancelled: threading.Event | None = None,
) -> MoveResult:
    """Rename one real entry, refusing path components and existing names."""
    result = MoveResult()
    if cancelled is not None and cancelled.is_set():
        result.cancelled = True
        return result
    try:
        if not name.strip() or name in {".", ".."} or "/" in name or "\\" in name or "\0" in name:
            raise ValueError("Bitte einen einzelnen gültigen Dateinamen eingeben.")
        source = Path(path)
        destination = source.with_name(name)
        info = source.lstat()
        if expected is not None and (
            not os.path.samestat(info, expected) or info.st_ctime_ns != expected.st_ctime_ns
        ):
            raise OSError("Der ausgewählte Eintrag wurde seit dem Öffnen des Menüs verändert.")
        if source.name == destination.name:
            result.skipped.append(path)
        else:
            _rename_noreplace(source, destination)
            result.moved.append((path, str(destination)))
    except (OSError, ValueError) as exc:
        result.errors.append((path, str(exc)))
    return result


def trash_paths(
    paths: list[str], *, cancelled: threading.Event | None = None,
    progress: Callable[[MoveProgress], None] | None = None,
) -> MoveResult:
    """Use the OS trash only; never fall back to deleting an entry."""
    result = MoveResult()
    sources = list(dict.fromkeys(paths))
    for position, path in enumerate(sources):
        if cancelled is not None and cancelled.is_set():
            result.cancelled = True
            break
        if progress is not None:
            progress(MoveProgress(position, len(sources), Path(path).name, phase="Papierkorb"))
        try:
            file = QtCore.QFile(path)
            if not file.moveToTrash():
                raise OSError(file.errorString() or "Systempapierkorb ist nicht verfügbar.")
            result.moved.append((path, file.fileName()))
        except (OSError, ValueError) as exc:
            result.errors.append((path, str(exc)))
    return result


class _MoveTask(QtCore.QRunnable):
    def __init__(
        self, job: str, paths: list[str], target: str, operation: str,
        *, expected: os.stat_result | None = None,
    ) -> None:
        super().__init__()
        self.job, self.paths, self.target = job, paths, target
        self.operation = operation
        self.expected = expected
        self.cancelled = threading.Event()
        self.signals = _MoveSignals()

    def run(self) -> None:
        try:
            def report(value):
                self.signals.progress.emit(self.job, value)
            if self.operation == "rename":
                result = rename_path(
                    self.paths[0], self.target, expected=self.expected, cancelled=self.cancelled,
                )
            elif self.operation == "trash":
                result = trash_paths(self.paths, cancelled=self.cancelled, progress=report)
            else:
                result = move_paths(
                    self.paths, self.target, cancelled=self.cancelled, progress=report,
                )
        except Exception as exc:
            result = MoveResult(errors=[(self.target, str(exc))])
        self.signals.finished.emit(self.job, result)


class FileMoveService(QtCore.QObject):
    """One shared worker serializes moves; cancellation never discards originals."""

    progress = QtCore.Signal(str, object)
    finished = QtCore.Signal(str, object)

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QtCore.QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._tasks: dict[str, _MoveTask] = {}
        self._closed = False

    def request(self, paths: list[str], target: str) -> str | None:
        return self._request(paths, target, "move")

    def request_rename(self, path: str, name: str, *, expected: os.stat_result) -> str | None:
        return self._request([path], name, "rename", expected=expected)

    def request_trash(self, paths: list[str]) -> str | None:
        return self._request(paths, "", "trash")

    def _request(
        self, paths: list[str], target: str, operation: str, *,
        expected: os.stat_result | None = None,
    ) -> str | None:
        if self._closed or not paths:
            return None
        job = uuid.uuid4().hex
        task = _MoveTask(job, list(paths), target, operation, expected=expected)
        task.signals.progress.connect(self._relay_progress)
        task.signals.finished.connect(self._finish)
        self._tasks[job] = task
        self._pool.start(task)
        return job

    @QtCore.Slot(str, object)
    def _relay_progress(self, job: str, value: MoveProgress) -> None:
        self.progress.emit(job, value)

    @QtCore.Slot(str, object)
    def _finish(self, job: str, result: MoveResult) -> None:
        self._tasks.pop(job, None)
        self.finished.emit(job, result)

    def cancel(self, job: str) -> None:
        task = self._tasks.get(job)
        if task is not None:
            task.cancelled.set()

    def shutdown(self) -> None:
        self._closed = True
        for task in self._tasks.values():
            task.cancelled.set()
