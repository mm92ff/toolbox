# Projektregeln

## Versionierung

- Jede abgeschlossene Aufgabe mit Codeänderungen erhält eine neue
  Versionsnummer. Das gilt auch für Fehlerkorrekturen sowie Änderungen an
  Build-Code und gebündelten Abhängigkeiten.
- Die nächste Beta-Version erhöht die zweite Zahl um eins, zum Beispiel
  `0.45-beta` auf `0.46-beta`. Die zentrale Versionsangabe steht in
  `app/constants.py`.
- Zusammengehörige Änderungen und deren Zwischenkorrekturen innerhalb derselben
  Aufgabe erhalten gemeinsam genau eine neue Version.
- Vor dem Abschluss und vor dem Erstellen von Paketen alle aktuellen
  Versionsangaben in Anwendung, Build-Dateien, Paketnamen und Dokumentation
  konsistent aktualisieren. Die Änderungen im Changelog unter der neuen Version
  mit Datum dokumentieren und die vorhandenen Versionsprüfungen ausführen.
- Neue Pakete tragen die neue Versionsnummer. Ältere Versionen auf dem Desktop
  erhalten und nicht durch eine neue Version überschreiben.
- Reine Analysen, reine Dokumentationsänderungen und erneute Builds
  unveränderter Quellen erhöhen die Version nicht.
- Historische Testberichte und frühere Changelog-Einträge behalten ihre
  ursprünglichen Versionsangaben. Versionsnummern von Drittkomponenten wie
  FFmpeg und dav1d bleiben von der Toolbox-Version unabhängig.

## Windows-VM-Tests

Bei beauftragten Windows-VM-Tests zuerst
[docs/windows-vm-testing.md](docs/windows-vm-testing.md) und die Windows-Abschnitte
der [README](README.md) lesen. Die Anleitung und die Helfer unter
`scripts/windows-vm/` sind die projektlokale Grundlage; der externe Wissensordner
ist dafür nicht erforderlich.

- VM-Zustand, Gastversion, SPICE-Adresse und Python-/Buildversionen neu prüfen.
  VM-Namen oder alte Testberichte sind kein Nachweis des aktuellen Zustands.
- Die nötige Inbetriebnahme erfolgt im Rahmen des beauftragten Tests. Keine
  eigenmächtigen Resets, fremden Prozessabbrüche oder Änderungen an
  Firewall-, Netzwerk- oder Schutzregeln durchführen.
- Eigene Testordner und eindeutig benannte Testdateien verwenden. Bestehende
  Desktopdateien und Papierkorbeinträge erhalten; nur eigene Einträge restaurieren.
- Nur eine eigene SPICE-Steuersitzung gleichzeitig benutzen. Native Windows-
  Drag-Tests brauchen eine unabhängige Maussteuerung und `QT_QPA_PLATFORM=windows`.
- Neue Läufe mit eigenen Kennungen, Berichten und Prüfsummen dokumentieren.
  Historische Erfolge niemals als Ergebnis eines neuen Laufs ausgeben.
- Große Binärdateien, Wheels, vollständige Logs und Screenshots bleiben unter
  `build/windows-vm/`. Dauerhafte Berichte stehen unter `docs/test-results/windows/`.

Der Bericht vom [06.11.2026](docs/test-results/windows/2026-11-06.md) beschreibt
einen lokalen VM-Testbuild, keinen veröffentlichten Release oder nachgewiesenen
GitHub-Actions-Lauf.
