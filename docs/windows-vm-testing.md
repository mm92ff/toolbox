# Toolbox unter Windows in einer VM testen

Diese Anleitung beschreibt den Linux-Host mit Virtual Machine Manager/libvirt
und einen Windows-Gast. Alle benötigten projektspezifischen Helfer liegen unter
[`scripts/windows-vm/`](../scripts/windows-vm/). Ein externer Wissensordner ist
nicht erforderlich.

Grundlage ist der tatsächliche Test vom 06.11.2026. Die wiederverwendbaren Helfer
wurden daraus aufbereitet; ihr eigener Prüfstand steht im Abschnitt
„Prüfstand der Helfer“. Den historischen Anwendungstest dokumentiert
[`test-results/windows/2026-11-06.md`](test-results/windows/2026-11-06.md).

## 1. Umgebung und Auftrag prüfen

Im Projektordner die Windows-Anforderungen in der [README](../README.md),
[`requirements-build-windows.txt`](../requirements-build-windows.txt) und die
Build-/Testskripte unter `scripts/` lesen. Aktuell ist der Windows-Build auf
Python **3.11.9**, PySide6 **6.11.1** und PyInstaller **6.21.0** abgestimmt.
Bei geänderten Pins diese Anleitung und die Helfer gemeinsam prüfen.

Auf dem Linux-Host:

```bash
virsh -c qemu:///system list --all
virsh -c qemu:///system domstate Windows-11-24H2-clone
virsh -c qemu:///system domdisplay Windows-11-24H2-clone
/usr/bin/python3 -c "import gi; gi.require_version('SpiceClientGLib','2.0'); print('SPICE vorhanden')"
```

`Windows-11-24H2-clone` war die verwendete Test-VM. Den Namen bei einem neuen
Lauf anhand der Bestandsaufnahme wählen. Der Gast meldete tatsächlich Build
26200; der VM-Name allein sagt nichts über die installierte Windows-Version.
Auch `spice://127.0.0.1:5900` war nur die damalige Adresse.

Eine ausgeschaltete Test-VM im Rahmen des beauftragten Tests gezielt starten:

```bash
virsh -c qemu:///system start Windows-11-24H2-clone
```

Ausstehende Windows-Updates und automatische Neustarts abwarten. Vor der
Bedienung eine aktuelle Aufnahme ansehen. Zugangsdaten bei Bedarf vom Benutzer
eingeben lassen; keine Passwörter in Helfern, Befehlen oder Berichten speichern.
Keine Schutzfunktionen oder Netzwerkregeln für den Test verändern.

Für die folgenden Host-Beispiele Werte aus der aktuellen Umgebung einsetzen:

```bash
TASK_VM='Windows-11-24H2-clone'
TASK_SPICE=$(virsh -c qemu:///system domdisplay "$TASK_VM")
TASK_RUN_ID="$(date +%Y%m%d-%H%M%S)"
TASK_VM_ROOT="tb-$TASK_RUN_ID"
TASK_BASE="$PWD/build/windows-vm/$TASK_RUN_ID"
mkdir -p "$TASK_BASE/input" "$TASK_BASE/results"
virsh -c qemu:///system screenshot "$TASK_VM" "$TASK_BASE/results/before.png"
```

Der Windows-Gast braucht eine angemeldete interaktive Sitzung und den
SPICE-Gastagenten. Die Python-GUI-Helfer prüfen derzeit mindestens 1280×800
nutzbare Arbeitsfläche und **100 % Windows-Skalierung**. Andere Skalierungen gelten als nicht
abgedeckt; die Helfer brechen dort ab, statt an falschen Positionen zu klicken.
Für den direkten Desktop-Test einen tatsächlich leeren Punkt auf der aktuellen
Aufnahme bestimmen.

## 2. Erst den ungefährlichen Zugriff nachweisen

Nur **eine eigene SPICE-Steuersitzung gleichzeitig** verwenden. Die Host-Helfer
sperren ihre eigene parallele Nutzung derselben URI. Ein zusätzlicher externer
Viewer kann den Agentzugriff trotzdem beeinflussen; fremde Viewer nicht pauschal
beenden. Übertragung vollständig beenden, danach den Befehlshelfer starten.

Eine kleine eigene CMD-Datei erstellen, beispielsweise `vm-probe.cmd`:

```bat
@echo off
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$o=@{passed=$true;test='read-only-probe';windows=[Environment]::OSVersion.Version.ToString();bits=[IntPtr]::Size*8;desktop=[Environment]::GetFolderPath('Desktop')}; Set-Clipboard ('TOOLBOX_PROBE_EINDEUTIGE_KENNUNG:' + ($o | ConvertTo-Json -Compress))"
```

`EINDEUTIGE_KENNUNG` vor dem Lauf ersetzen und im Aufruf denselben Marker nutzen.
Keine alte Ergebnisdatei wiederverwenden. Der SPICE-Transfer legt Dateien in der
verwendeten VM auf dem Windows-Desktop ab. Bei Desktop-Umleitung den gemeldeten
Pfad verwenden; `%USERPROFILE%\Desktop` ist dann möglicherweise falsch.

```bash
/usr/bin/python3 scripts/windows-vm/spice_transfer.py \
  --uri "$TASK_SPICE" "$TASK_BASE/input/vm-probe.cmd"
```

In einer UTF-8-Datei `probe-command.txt` steht nur die kurze Startzeile:

```text
cmd /c "%USERPROFILE%\Desktop\vm-probe.cmd"
```

```bash
/usr/bin/python3 scripts/windows-vm/spice_run.py \
  --vm "$TASK_VM" --uri "$TASK_SPICE" \
  --command-file "$TASK_BASE/input/probe-command.txt" \
  --marker TOOLBOX_PROBE_EINDEUTIGE_KENNUNG: \
  --result "$TASK_BASE/results/probe.json" --timeout 90
```

Der Befehlshelfer überträgt den ausdrücklich angegebenen Befehl über die
Zwischenablage und öffnet „Ausführen“. Enter folgt erst nach bestätigter
Clipboard-Anforderung. Er speichert ausschließlich JSON mit dem passenden Marker
und liefert nur bei **`passed: true`** Exitcode 0. Nicht passende Clipboard-Inhalte
werden nicht protokolliert. Ein Timeout beendet den Gastprozess nicht automatisch.

## 3. Quellen und Offline-Abhängigkeiten vorbereiten

Der Quell-Snapshot umfasst den **aktuellen Arbeitsstand**, auch noch nicht
eingecheckte und neue Quelldateien. `.github`, die Testauswahl und die lokale
Anleitung gehören dazu. Linux-`.venv`, `.git`, private Schlüssel und Buildausgaben
werden nicht mitgenommen. `source-manifest.json` hält Basis-Commit,
Einzeldatei-Prüfsummen und Archiv-Prüfsumme fest.

Windows-Wheels auf dem Linux-Host herunterladen; ein vorhandener passender
Wheel-Cache kann stattdessen explizit angegeben werden:

```bash
.venv/bin/python -m pip download \
  --dest "$TASK_BASE/input/wheels" --platform win_amd64 \
  --python-version 311 --implementation cp --abi cp311 --only-binary=:all: \
  -r requirements-build-windows.txt
```

Falls im Gast kein geeignetes Python vorhanden ist, das offizielle portable
CPython-NuGet-SDK in den eigenen Eingabeordner herunterladen:

```bash
curl --fail --location --output "$TASK_BASE/input/python.3.11.9.nupkg" \
  https://api.nuget.org/v3-flatcontainer/python/3.11.9/python.3.11.9.nupkg
```

Für den EXE-Build werden außerdem die beiden Qt-Lizenztexte benötigt. URLs und
SHA256 stehen im Abschnitt `$GnuLicenses` von
[`scripts/build-windows-release.ps1`](../scripts/build-windows-release.ps1).
Diese geprüften Dateien als `QT-LGPL-3.0.txt` und `QT-GPL-3.0.txt` unter
`$TASK_BASE/input/licenses/` ablegen. `prepare.py` und `build_exe.py` vergleichen
sie mit den Hashes aus dem Buildskript. Keine fremden FFmpeg-Binärdateien aus
`PATH` einsammeln.

Seit Toolbox 0.47 enthalten Windows-EXEs den geprüften FFmpeg-/FFprobe-Build mit
AV1-Softwaredecoder. Vor dem Snapshot auf Linux
`./scripts/build-windows-ffmpeg.sh` ausführen. Die beiden resultierenden
Windows-Medienarchive müssen ebenfalls in das Offline-Bundle:

```bash
/usr/bin/python3 scripts/windows-vm/prepare.py \
  --project "$PWD" --output "$TASK_BASE/package" \
  --wheels "$TASK_BASE/input/wheels" \
  --python-sdk "$TASK_BASE/input/python.3.11.9.nupkg" \
  --licenses "$TASK_BASE/input/licenses" \
  --windows-ffmpeg "$PWD/dist-source/Toolbox-ffmpeg-7.0.2-dav1d-1.5.4-zlib-1.3.2-windows-x86_64.zip" \
  --windows-ffmpeg-source "$PWD/dist-source/Toolbox-ffmpeg-7.0.2-dav1d-1.5.4-zlib-1.3.2-windows-x86_64-source.tar.xz" \
  --guest-folder "$TASK_VM_ROOT" --run-id "$TASK_RUN_ID" \
  --desktop-x 1550 --desktop-y 850
```

Die Desktop-Koordinaten sind ein **Beispiel aus der 1920×1080-Testumgebung**.
Vorher anhand der aktuellen Aufnahme ersetzen. Ohne beide Angaben wird kein
Desktop-Launcher erstellt. `native_desktop.py` kontrolliert zusätzlich, ob dort
wirklich ein Desktop-Fenster liegt.

Alternativ `--python-sdk` weglassen und über `--guest-python` den geprüften
absoluten Pfad eines vorhandenen Windows-Python angeben. Die neue Test-`.venv`
wird trotzdem separat erstellt. Ein kurzer Gastordner verhindert MAX_PATH-Probleme;
Registry- oder PATH-Änderungen sind dafür nicht nötig.

`prepare.py` erzeugt ein eindeutig benanntes Bundle, kurze CMD-Launcher,
Startbefehlsdateien und `transfer-hashes.json`. Ein nicht leerer Ausgabeordner
wird abgewiesen. Launcher und Bundle haben eine Laufkennung, damit alte
Desktop-Dateien nicht unbemerkt als neuer Transfer verwendet werden.

## 4. Übertragen und Windows-Tests ausführen

```bash
/usr/bin/python3 scripts/windows-vm/spice_transfer.py --uri "$TASK_SPICE" \
  "$TASK_BASE/package/toolbox-$TASK_RUN_ID-bundle.zip" \
  "$TASK_BASE/package/toolbox-$TASK_RUN_ID-source.cmd"

/usr/bin/python3 scripts/windows-vm/spice_run.py \
  --vm "$TASK_VM" --uri "$TASK_SPICE" \
  --command-file "$TASK_BASE/package/source-command.txt" \
  --marker "TOOLBOX_TEST_$TASK_RUN_ID:" \
  --progress-marker "TOOLBOX_PROGRESS_$TASK_RUN_ID:" \
  --result "$TASK_BASE/results/source.json" --timeout 1200
```

Der Bootstrap verweigert vorhandene Gast-Testordner, entpackt die bekannte
Quelle, erstellt die Windows-`.venv` und installiert die festgelegten Pakete
**offline**. `guest_tests.py` führt `pip check`, die Windows-Auswahl aus
`scripts/test-windows-release.ps1` und Ruff aus. So funktioniert die Auswahl
auch mit Windows PowerShell 5; das originale PS1-Gate selbst setzt PowerShell 7
wegen `$IsWindows` voraus.

Im Gast gilt `QT_QPA_PLATFORM=windows`, UTF-8 für Python-Ausgaben. Das Offscreen-
Modul hatte fehlende Schriften und verfälschte die visuellen Prüfungen.
Skips und ausgeschlossene Linux-Module mit Gründen getrennt protokollieren.
Ein grüner Linux-Test ersetzt keinen Windows-Test.

Die Helfer sind auch direkt mit einem passenden Gast-Python aufrufbar:

```powershell
$r = Join-Path $env:USERPROFILE 'tb-EIGENE_KENNUNG'
& "$r\venv\Scripts\python.exe" "$r\source\scripts\windows-vm\native_outgoing.py" `
  --project "$r\source" --work-dir $r --run-id EIGENE_KENNUNG
```

`--reports` überschreibt den Ergebnisordner; Standard ist
`WORK/reports/RUN_ID`. `--marker` und `--progress-marker` sind optional für direkte
Gastaufrufe. Für einen Wiederholungsversuch eine neue Kennung oder einen neuen
Ergebnisordner benutzen. Bereits vorhandene Ergebnisberichte werden nicht
überschrieben. Jeder Helfer bietet `--help`, auch auf dem Host.

## 5. Echte Explorer-, Desktop- und Papierkorbprüfungen

Die generierten Launcher für `outgoing`, `incoming` und gegebenenfalls `desktop`
wie beim Source-Test jeweils **nacheinander** übertragen und starten:

```bash
/usr/bin/python3 scripts/windows-vm/spice_transfer.py --uri "$TASK_SPICE" \
  "$TASK_BASE/package/toolbox-$TASK_RUN_ID-outgoing.cmd"

/usr/bin/python3 scripts/windows-vm/spice_run.py \
  --vm "$TASK_VM" --uri "$TASK_SPICE" \
  --command-file "$TASK_BASE/package/outgoing-command.txt" \
  --marker "TOOLBOX_OUTGOING_$TASK_RUN_ID:" \
  --progress-marker "TOOLBOX_PROGRESS_$TASK_RUN_ID:" \
  --result "$TASK_BASE/results/outgoing.json" --timeout 300
```

Für die anderen Helfer `outgoing` durch `incoming` beziehungsweise `desktop`
ersetzen und den Ergebnismarker entsprechend großschreiben.

| Helfer | Tatsächliche Prüfungen |
| --- | --- |
| `native_outgoing.py` | Datei, Ordner und Mehrfachauswahl zum Explorer; Ctrl-Kopie; Esc-Abbruch; Entf mit aktivierter Option; Settings und Help |
| `native_incoming.py` | Datei und Ordner vom echten Explorer in den Ordner-Tab; Inhalt und Anzeige aktualisiert |
| `native_desktop.py` | Datei und Ordner auf den echten Windows-Desktop; eigene Testeinträge danach zurück in den Testordner |

Die Maussteuerung läuft durch `pointer_steps.py` in einem **unabhängigen Prozess**.
Qt-Timer im selben Prozess konnten während des nativen Windows-OLE-Drags die
restlichen Mausbewegungen nicht zuverlässig ausführen. Ein quittierter
Mausbefehl belegt noch keinen erfolgreichen Dateitransfer: Quelle, Ziel,
Dateiinhalt und Modellaktualisierung werden kontrolliert.

Vor einem Drag Dateimodell, Kartenposition und Auswahl abwarten. Gerade der
Desktop-Ordnerfall brauchte einen getrennten Versuch mit stabiler Auswahl.
Keine festen Bildschirmkoordinaten aus einem alten Screenshot blind übernehmen.
Für einzelne beobachtete Klicks steht `vm_click.py --vm ... --width ...
--height ... X Y` zur Verfügung.

Papierkorbtests arbeiten ausschließlich mit eigenen Dateien im eigenen
Testordner. Die durch Qt gemeldeten Ablageorte werden auf Inhalt geprüft und
genau diese Einträge über den Systempapierkorb wiederhergestellt. Niemals den
gesamten Papierkorb leeren. Fehlender Papierkorb, fehlende Restore-Möglichkeit
oder geänderte Testdaten sind ein fehlgeschlagener Test mit Diagnose.

## 6. Windows-EXE bauen und separat prüfen

Den `build`-Launcher wie oben übertragen und mit Marker
`TOOLBOX_BUILD_<RUN_ID>:` starten; Timeout bis 1200 Sekunden. Er verwendet
`build_exe.py`, das mit dem Projekt-Spec einen **lokalen Testbuild** erzeugt.
Für offizielle Releases bleiben README, `build-windows-release.ps1` und der
Windows-Workflow maßgeblich.

Der Helfer prüft Python und Paket-Pins, Quellmanifest und Lizenz-Prüfsummen.
Die EXE wird allein in einen frischen Ordner kopiert und von dort getestet:

- Quell-Test und EXE-Build prüfen die Medienarchive gegen die festgelegten
  Prüfsummen und führen sechs echte Formatfälle aus: H.264, H.265 8/10 Bit,
  VP9 und AV1 8/10 Bit.
- Der Frozen-Smoke bekommt `TOOLBOX_SMOKE_VIDEO_FIXTURES`. Er erzeugt die
  Vorschaubilder mit dem tatsächlichen Anwendungscode, prüft den Decoderpfad
  innerhalb von `_MEI...` und protokolliert beide eingebetteten Binärprüfsummen.
  PATH enthält dabei nur System32; FFmpeg-Umgebungsüberschreibungen sind leer.
  Das Ergebnisbild liegt unter `video-previews/video-previews.png` im Berichtordner.

- Frozen-Smoke mit frischem JSON-Bericht, Exitcode, Icon und nativer Qt-Plattform.
- Zusätzlich normaler sichtbarer Fensterstart und reguläres Schließen.
- Onefile-`_MEI...`-Extraktion während des Laufs, Bereinigung nach dem Ende.
- Größe, Version und SHA256 des tatsächlichen Artefakts.

APPDATA, LOCALAPPDATA und temporäre Dateien liegen im Testordner. Windows-
QSettings können zusätzlich benutzerspezifische Registry-Einstellungen der App
verwenden; deshalb einen eigenen VM-Testbenutzer beziehungsweise einen dafür
vorgesehenen Klon einsetzen, kein produktives Benutzerprofil.

`--copy-to` kopiert die bestandene EXE optional an einen ausdrücklich angegebenen
Ort und vergleicht den Hash. Vorhandene gleichnamige EXEs werden erhalten.
Keinen pauschalen Prozessabbruch anhand des Fenstertitels durchführen: Der Helfer
ordnet das Fenster der eigenen Onefile-Prozessfamilie zu.

## 7. Ergebnisse zurückholen und aufräumen

Kleine JSON-Berichte kommen über den passenden SPICE-Marker zurück. Vollständige
Logs, Screenshots und EXE verbleiben zunächst im eigenen Gast-Testordner.
Für größere Dateien kann eine **bereits vorhandene** Freigabe genutzt werden.
Beim historischen Lauf war das `\\192.168.122.1\Testing`; die Helfer setzen diese
Freigabe nicht voraus und richten keine Netzfreigaben ein.

Vor dem Kopieren Ziel und Berechtigung prüfen. Einen neuen Transferordner wählen,
EXE kopieren und SHA256 im Gast und auf Linux vergleichen. Nur das tatsächlich
geprüfte Artefakt auf einen gewünschten Desktop legen; bestehende Dateien erhalten.

Eigene Desktop-Launcher und Transferarchive anhand von `transfer-hashes.json`
entfernen. Dabei nur die eindeutig benannten Dateien der eigenen Laufkennung
auswählen, nicht generische Hostdateien wie `source.zip`. Beispiel im Gast,
nachdem die passende Hashdatei an einem bekannten eigenen Ort bereitliegt:

```powershell
$desktop = [Environment]::GetFolderPath('Desktop')
$runId = 'EIGENE_KENNUNG'
$hashes = Get-Content -Raw -Encoding UTF8 'PFAD_ZUR_TRANSFER_HASHDATEI' | ConvertFrom-Json
foreach ($entry in $hashes.PSObject.Properties) {
    if (!$entry.Name.StartsWith("toolbox-$runId-")) { continue }
    if ([IO.Path]::GetFileName($entry.Name) -ne $entry.Name) { throw 'Ungültiger Dateiname' }
    $file = Join-Path $desktop $entry.Name
    if ((Test-Path -LiteralPath $file -PathType Leaf) -and
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -eq $entry.Value) {
        Remove-Item -LiteralPath $file
    }
}
```

Geänderte oder nicht eindeutig zugeordnete Dateien behalten. Eigene
Desktop-Testdateien und eigene Papierkorbeinträge restaurieren. Testordner für
Nachprüfungen bei Bedarf erhalten. Eine gestartete VM nicht ungefragt zurücksetzen
oder herunterfahren; den Endzustand im Bericht nennen.

Für jeden Lauf dokumentieren:

1. Datum, VM, tatsächlichen Gast-Build, Python-/Qt-/Buildversionen.
2. Quellstand einschließlich nicht eingecheckter Änderungen und Prüfsummen.
3. Bestandene Tests, Fehler, Skips und ausgeschlossene Module mit Gründen.
4. Praktische GUI-Fälle und Screenshots; Fehlversuche separat aufbewahren.
5. Gebautes Artefakt, Größe, SHA256, Start-/Schließprüfung und Endzustand.

Kompakte dauerhafte Berichte gehören nach `docs/test-results/windows/`.
Binärdateien, Wheels, Profile, vollständige Logs und große Screenshot-Sammlungen
gehören in das ignorierte `build/windows-vm/`. Kein lokaler VM-Erfolg belegt
automatisch einen GitHub-Actions-Lauf oder einen veröffentlichten Release.

## Prüfstand der Helfer

Die aufbereiteten CLI-Helfer wurden am 06.11.2026 selbst erneut geprüft:
26 gezielte Helfertests, insgesamt 526 Linux-Tests sowie ein echter Windows-
Durchlauf mit 371 bestandenen Tests und 14 begründeten Skips. Alle zehn nativen
Dateifälle und der EXE-Build mit Smoke, sichtbarem Start, regulärem Schließen
und Onefile-Bereinigung bestanden ebenfalls.

Der genaue Prüfstand und die getesteten Quellarchive stehen im
[separaten Helferbericht](test-results/windows/2026-11-06-helpers.md).
Historische Testzahlen gelten nicht automatisch als Nachweis für spätere Fassungen.

## Herkunft und technische Referenzen

Die Anleitung übernimmt die allgemeinen Erfahrungen der zuvor bereitgestellten
„Windows-VM-Testanleitung“ (Stand 01.11.2026) und ergänzt sie um den Toolbox-Lauf.
Die damaligen externen Dateien werden zur Ausführung nicht benötigt.

- [libvirt / virsh](https://www.libvirt.org/manpages/virsh.html)
- [SPICE MainChannel](https://www.spice-space.org/api/spice-gtk/SpiceMainChannel.html)
- [QEMU-Eingaben](https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html#command-input-send-event)
- [CPython unter Windows / NuGet](https://docs.python.org/3.11/using/windows.html#the-nuget-org-packages)
- [Qt-Plattformen](https://doc.qt.io/qt-6/qpa.html)
- [PyInstaller-Betriebsarten](https://pyinstaller.org/en/stable/operating-mode.html)
