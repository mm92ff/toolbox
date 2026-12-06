from __future__ import annotations

import re
from pathlib import Path
import xml.etree.ElementTree as ET

from app import constants
from app.services import ffmpeg_downloader


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_release_version_is_consistent_across_linux_metadata() -> None:
    version = constants.VERSION
    assert re.fullmatch(r"0\.\d+-beta", version)

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    appdata = (PROJECT_ROOT / "packaging/linux/io.github.toolbox.Toolbox.appdata.xml").read_text(
        encoding="utf-8"
    )
    verifier = (PROJECT_ROOT / "scripts/verify-linux-release.sh").read_text(encoding="utf-8")

    assert f"Version: `{version}`" in readme
    assert f"Toolbox-{version}-x86_64.AppImage" in readme
    assert f'<release version="{version}"' in appdata
    assert ET.fromstring(appdata).find("releases/release").attrib["version"] == version
    assert f"Toolbox-{version}-x86_64.AppImage" in verifier
    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## \[(0\.\d+-beta)\]", changelog, re.MULTILINE).group(1) == version

    asset_name = f"Toolbox-{version}-ffmpeg-{constants.FFMPEG_INTERNAL_BUILD_ID}-linux-x86_64.tar.xz"
    assert ffmpeg_downloader.LINUX_X86_64_URL.endswith(f"/v{version}/{asset_name}")
    manifest = (PROJECT_ROOT / "packaging/linux/ffmpeg-runtime-7.0.2.sha256").read_text()
    assert manifest.split()[1] == asset_name


def test_current_docs_do_not_reference_an_older_build_filename() -> None:
    current_minor = int(constants.VERSION.split(".", 1)[1].split("-", 1)[0])
    current_files = (
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "packaging/README.md",
        PROJECT_ROOT / "scripts/verify-linux-release.sh",
        PROJECT_ROOT / "THIRD_PARTY_NOTICES.md",
        PROJECT_ROOT / "packaging/linux/FFMPEG-SOURCE.md",
    )
    old_pattern = re.compile(r"Toolbox-0\.(\d+)-beta-(?:x86_64\.AppImage|amd64\.deb|windows-|ffmpeg-)")

    for path in current_files:
        text = path.read_text(encoding="utf-8")
        referenced_minors = {int(value) for value in old_pattern.findall(text)}
        assert referenced_minors <= {current_minor}, path
