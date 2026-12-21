# Betrieb

Die nachfolgenden Release- und Providerabschnitte enthalten historische
Arbeitsprotokolle; Formulierungen wie „aktiv“ beziehen sich dort auf das
jeweilige Datum. Den zuletzt belegten Stand zeigt [STATUS.md](STATUS.md).
Vor jedem Eingriff Live-Health, Dienste, Konfiguration und Quellenstand erneut
prüfen. Das aktuelle Direct-Artefakt heißt `artifacts/schulpilot-android.apk`;
Anweisungen zu früheren Test-APK-Namen oder einem kostenlosen Standard nicht
unbesehen auf bestehende Installationen anwenden.

## Browserprüfungen für den Webbuild

Der [Browserlauf auf main](https://github.com/meinzeug/schuleschlau/actions/runs/50725668059/job/156527799827)
meldete in seinem ersten Versuch alle 49 Fälle als bestanden. Trotzdem
beendete GitHub den Job beim Ablauf der 25 Minuten. Der Job umfasst
außerdem die Installation der Werkzeuge, die Analyse und den Webbuild.

Die CI führt die Browserfälle in zwei parallelen Prozessen auf demselben
Runner aus. Beide verwenden den frisch erzeugten Webbuild, aber getrennte
Testverzeichnisse und SQLite-Datenbanken. Die Gruppe mit der Lernwoche
und den Abrufübungen umfasst mit dem Mathe-Fototest 18 Fälle. Die Gruppe mit Fotoauswahl,
Elternansichten und Anmeldung umfasst 32 Fälle. Der
[Runner](../qa/run_notebook_local_browser.py) prüft beide JUnit-Berichte
zusammen. Ein fehlgeschlagener Prozess, ein Fall in der falschen Gruppe,
ein Duplikat oder ein fehlender oder übersprungener Fall verhindert die
Freigabe. Die Zeitgrenze bleibt unverändert.

Der [Mathe-Fototest](../backend/tests/test_math_photo_browser.py) setzt
die Uhr im isolierten Backend auf 12 Uhr UTC. Seine künstlichen Preis-
und Modellfreigaben müssen dieselbe Uhr lesen. Im [Lauf vom 21.12.2026](https://github.com/meinzeug/schuleschlau/actions/runs/50811614753/job/156810933060)
stoppte die Fotoabgabe. Lokal ließ sich der Fehler nach 12:05 Uhr UTC
wiederholen. Die Freigaben trugen dann eine um mehr als fünf Minuten
vorausliegende Uhrzeit. Der [Regressionstest](../backend/tests/test_model_routing.py)
belegt, dass die Routenprüfung weiterhin Zeitstempel ablehnt, die mehr
als fünf Minuten in der Zukunft liegen oder älter als 31 Tage sind.

Lokal nach dem Webbuild und der Installation der Testabhängigkeiten
aus dem Projektstamm ausführen. Ohne `--parallel` laufen dieselben
Tests nacheinander. Beide Varianten benötigen ausschließlich künstliche
Testdaten und keine Anbieterzugänge.

```sh
python -m unittest discover -s qa -p test_run_notebook_local_browser.py
python qa/run_notebook_local_browser.py --web-dir app/build/web --parallel
```

## Fehlgeschlagene Flutter-Prüfung wiederholen

Zuerst den betroffenen Schritt und den Quellstand prüfen. Bei einem
Fehler in der Anwendung oder im Test den korrigierten Stand erneut prüfen
lassen. Soll derselbe Commit noch einmal geprüft werden, in GitHub Actions
**alle Jobs** des Laufs wiederholen. Auf der Kommandozeile genügt
`gh run rerun <Laufnummer>` ohne `--failed`.

Die [Abschlussprüfung](../scripts/run_flutter_shard.py) vergleicht die
Berichte aller drei Flutter-Testgruppen mit Commit, Laufnummer und
Versuchsnummer. Bei einer Teilwiederholung können bestandene Testgruppen
ihre alten Berichte behalten. Das führt auch nach erfolgreichem Browsertest
zu `stale_incomplete_or_different_source_receipt`, wie beim
[zweiten Versuch des Laufs 50690565422](https://github.com/meinzeug/schuleschlau/actions/runs/50690565422/attempts/2).
Bei dieser Meldung auch Quellstand und Vollständigkeit kontrollieren.
Erst den erfolgreichen Gesamtstand für die Freigabe verwenden.

## Lernpläne und Aufgabenraum1.25.0+96 · 23.10.2026

Aktiv `20261023T061617Z-a02314d`, Schema0031, alle fünf Dienste aktiv.
Gebundener regulärer Build und öffentlicher Web-/APK-Bytevergleich bestanden.
Konfigurationssicherung `learning96-config-20261023T040915Z`,
verschlüsselte Datenbank-/Uploadbackups `20261023T041754Z.tar.enc, 20261023T041756Z.tar.enc`, Result=success.
Konfiguration und Google-Nachweis erhalten; vorheriger Release95 nach
Quellen-/Schema-/Jobprüfung kompatibel aktivierbar. Details und Grenzen:
[RELEASE_96_2026_10_23.md](RELEASE_96_2026_10_23.md).

## Schulbuddy1.24.1+95 · 23.10.2026

Aktiv `20261023T054250Z-4ae6f3e`, Schema0031. Alle fünf Dienste aktiv,
öffentliche APK-/Webdatei bytegleich zum gebundenen Build. Geschützte
Konfiguration `buddy95-config-20261023T033900Z`, Datenbankbackups034427Z/034430Z,
Result=success. Vorheriger Release94 bleibt nach Quellen-/Schema-/Jobprüfung
kompatibel aktivierbar. Details: [RELEASE_95_2026_10_23.md](RELEASE_95_2026_10_23.md).

## Gestaltungsrelease1.24.0+94 · 23.10.2026

Aktiv `20261023T051618Z-de5e0a8`, Schema0031, alle fünf Schulpilotdienste aktiv.
Gebundener regulärer Web-/Direct-/Play-Build, öffentliche Hashprüfung und
öffentliche Desktop-/Mobil-Browserprobe bestanden. Konfiguration geschützt
unter `/var/backups/schulpilot/ui94-config-20261023T031038Z` gesichert;
Datenbankbackups031754Z/031757Z, Result=success. Konfiguration bleibt bytegleich.
Vorheriger Release `20261022T224256Z-da02551` bleibt erhalten und bei gleichem
Schema nach kontrolliertem Anhalten der Reparaturdienste kompatibel aktivierbar.
Details, Beleggrenzen und vollständige Hashes in
[RELEASE_94_2026_10_23.md](RELEASE_94_2026_10_23.md).

## Adaptive Lernbegleitung / OpenRouter, Schema0023

Operatoranleitung, Geldbeträge/Gebührenbelege, Datenschutzrouten, begrenzte Probe
und Rückweg in [ADAPTIVE_OPENROUTER.md](ADAPTIVE_OPENROUTER.md). Aktive Version,
Backup und tatsächliche Abnahme ausschließlich STATUS.md/Handoff entnehmen.
Keine zusätzlichen Dienste oder Firebase-Änderungen.

## Fachhefter1.6.1+37

Aktiv20261018T155252Z-56f1112, Schema0018, Backup success/Exit0 und sieben
Dienste geprüft. Rückweg auf20261018T152551Z-007c570 ohne Datenrücksicherung
oder Schema-Downgrade; installierte APKs werden nicht heruntergestuft.
Private Fotos bleiben in /var/lib/schulpilot, öffentliche Cover im Web-/APK-
Bundle. Keine zusätzlichen Dienste. Tatsächliche Browser-/Android-/OTA-
Abnahme und Testfamilienlöschung in STATUS/Handoff; Bedienung NOTEBOOKS.md.

## PDF-Notenimport1.5.0+35

Aktiv20261018T132538Z-87f9cf6, Schema0017, Sicherung und Dienste geprüft.
PDFs ausschließlich lokal; kein zusätzlicher Dienst oder Provider. Migration,
Aufbewahrung und sichere Rückweggrenzen: [GRADE_PDF_IMPORT.md](GRADE_PDF_IMPORT.md).
Reproduzierbare öffentliche/native Prüfung und tatsächliche Ergebnisse in
STATUS/Handoff. Künstlichen Haushalt nach Exportprüfung normal löschen.


## Sprachwerkstatt-Korrektur · 18.10.2026

Aktiver Release 20261018T125246Z-8ada817, Produktcommit8ada817.
Belegfix und Ergänzung 1.4.4+34 erlauben eine ausdrückliche Wiederaufnahme aus einer frischen Kindersitzung.
Keine Migration: Schema bleibt 0016, ältere Clients bleiben bedienbar.
Vor Aktivierung regulär sichern und nur SCHULPILOT-Dienste erneuern.
Kompatibler Code-Rückweg auf `20261018T121428Z-9e53947`, zusätzliche Aufträge
erst kontrolliert abarbeiten; keine Datenrücksicherung und kein Schema-Downgrade.

Lokaler einmaliger Reparaturweg für ausdrücklich beauftragte Fehler steht in
LANGUAGE_LEARNING.md. Alte Job-/Verbrauchsbelege erhalten, normale Reservierung
und Worker verwenden. Kein ungeschützter Operatorendpunkt und kein automatischer Retry. Der normale
authentifizierte Kinder-POST verlangt eine neue bewusste Aktion; lokale
Reparatur und Kinderaktion zusammen höchstens ein Zusatzauftrag je Projekt.
Abgemeldete Sitzung niemals reaktivieren; nach normalem Login ursprünglichen
Projektlink öffnen und „Erneut vorbereiten“ wählen.
Abnahme: eigenes normales künstliches Konto vorbereiten mit
`scripts/prepare_language_smoke.py`; nach gesichertem Deployment
`node qa/workshop_exam.mjs --run --expected-commit <vollständiger Produktcommit>`,
danach `qa/android_workshop_exam.py` und `qa/workshop_exam_cleanup.py`.
Fehlgeschlagene KI-Aufträge nicht durch erneuten Skriptstart neu erzeugen.
Aktivierung und tatsächlich erzielte Ergebnisse in STATUS/Handoff nachlesen.

## Foto-Wortschatz 1.4.3+33

Aktiviert am 18.10.2026: `20261018T112557Z-48add35`. Sicherung erfolgreich,
Schema und sieben vorhandene Dienste tatsächlich geprüft. Öffentliche/nativ
beobachtete Abnahme und Grenzen stehen in STATUS/Handoff.

Keine Schemaänderung, Datenbank bleibt auf 0016. Verwendet vorhandene private
Wortschatztabellen und dieselben Quellen-/Export-/Löschwege. Wörtliche Übernahme
im Bestätigungsvorgang benötigt keine weitere KI-Reservierung; unklare Paare
bleiben offen. Bestehende manuelle und ausdrückliche KI-Importe bleiben erhalten.
Vor Aktivierung erfolgreiche Sicherung prüfen. Kompatibler Rückweg auf
`20261018T101528Z-505312c` ohne Schema-Downgrade; vorhandene Wörter/Antworten
erhalten. APKs werden nicht automatisch heruntergestuft. Im alten Backend
bleibt das neue Wörter-Menü bedienbar; das neue nachträgliche Übernehmen einer
Seite fehlt dort. Vorwärtskorrektur bevorzugen.

Abnahme nur mit dem eigenen regulären künstlichen Haushalt:
`scripts/prepare_language_smoke.py`, `node qa/material_words.mjs --run`,
nach tatsächlichem OTA `qa/android_material_words.py`, anschließend
`qa/material_words_cleanup.py --run`. Private Checkpoints in artifacts bleiben
0600 und außerhalb von Git. Fehlgeschlagene OCR-Aufträge nicht automatisch
wiederholen. Aktivierten Release und reale Ergebnisse in STATUS/Handoff prüfen.

## Designrelease 1.4.2+32

Gemeinsame Flutter-Gestaltung ohne Schemaänderung; Datenbank bleibt auf 0016.
Keine Provider-, Sitzungs-, Firebase- oder Familienänderung durch den Release.
Vor Aktivierung die reguläre Sicherung mit Result=success prüfen.
Vorheriger Code: `20261017T202938Z-dd6e30c`; mit `--rollback-compatible`
reaktivierbar, additive Tabelle 0016 erhalten. Keine Datenrücksicherung und kein
Schema-Downgrade für eine Gestaltungskorrektur. Installierte APKs werden nicht
automatisch heruntergestuft; eine Vorwärtskorrektur bevorzugen.
Aktivierung und tatsächliche Abnahme erst nach den Ergebnissen in STATUS/Handoff
als erfolgt behandeln. Detailregeln: [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).

## Benachrichtigungsrelease 1.4.1+31

Migration 0016 ergänzt ausschließlich private Lesemarkierungen in
`notification_reads`; keine bestehenden Quellen, Antworten, Noten, Lernzeiten,
Provider- oder Firebasefreigaben umschreiben. Vor Aktivierung wie bisher eine
erfolgreiche verschlüsselte Sicherung prüfen. Deployment baut keine zusätzliche
Infrastruktur. API und vorhandener Worker verwenden dieselbe Datenbank.

Rückweg auf `20261017T140346Z-58f2c8c`: Eigene laufende Aufträge kontrolliert
beenden, sichern und den vorherigen Release mit den bisherigen Werkzeugen
mit `--rollback-compatible` aktivieren. Tabelle 0016 erhalten; kein Datenbank-Downgrade und kein Restore über
neuere Familienverläufe. Alte Push-APIs und das feste neutrale `/app`-Payloadziel
bleiben kompatibel. Die neue Glocke/Lesemarker fehlen im alten Clientcode;
installierte Android-APKs werden nicht automatisch heruntergestuft.
Aktivierten Release und tatsächlich beobachtete Zustellung in STATUS/Handoff
nachlesen; In-App-, FCM-Annahme- und sichtbare Geräteprüfung getrennt halten.
Bedienung und Prüfwerkzeuge: [NOTIFICATIONS.md](NOTIFICATIONS.md).
Die neue APK 31 behält beim Backend-Rückweg ihre Glocke; der ältere Server kennt
die Übersicht nicht und zeigt dort einen Ladehinweis. Gerätefreigabe unter
Konto sowie die bisherigen Lernabläufe bleiben verfügbar. Deshalb eine
Vorwärtskorrektur bevorzugen. Dies ist ein dokumentierter Rückweg, kein in
dieser Sitzung ausgeführter produktiver Rollback.

## Aktiver Sprachrelease 1.4.0+30

Am 17.10.2026 aktiviert: `20261017T140346Z-58f2c8c`, Schema 0015.
Der tatsächlich geprüfte vorherige Zeiger ist `20261017T135240Z-74fa0fb`;
dieser kennt bereits 0015, die Sprachbewertung und beide neuen Auftragsarten.
Ein Code-Rückweg zwischen diesen beiden Releases ist ohne Schema-Downgrade
kompatibel; laufende Aufträge trotzdem kontrolliert beenden und sichern.
Installierte APKs werden nicht automatisch heruntergestuft. Für einen Rückweg
auf Code vor 0015 gelten ausdrücklich die strengeren Vorgaben unten.

Öffentliche Foto-/Sprachprüfung nur mit eigenem künstlichem Haushalt:
`scripts/prepare_language_smoke.py`, `qa/language_learning.mjs --run`, danach
eigene Emulatorprüfung `qa/android_language.py --run`. Der geschützte lokale
Kontodatensatz enthält auch Wiederaufnahme-IDs. Keine fehlgeschlagenen Aufträge
automatisch erneut erzeugen. Der einmalige Flag `--retry-failed-context` ist nur
eine bewusste Nachprüfung nach nachgewiesener Korrektur, keine Produkt-Automatik.
Nach erfolgreicher Web-/nativer Prüfung kontrolliert `qa/language_cleanup.py --run`
den privaten Export in Arbeitsspeicher, löscht ausschließlich den eigenen
Testhaushalt und prüft die alten Sitzungen. Alternativ erlaubt
`scripts/prepare_language_smoke.py --cleanup` die Bereinigung auch nach Abbruch.
Der aktuelle künstliche Haushalt wurde bereits gelöscht; keine Testzugänge
oder Exportdateien öffentlich bereitstellen. Ergebnisse in STATUS/Handoff.

## Migration 0014 und Rückweg

Release 1.3.0+28 ergänzt `school_grades` und `children.grade_planning_enabled`; keine vorhandenen Antworten, Lernzeiten, Quellen, Familien oder Providerdaten werden migriert/umgeschrieben. Die Standardfreigabe betrifft ausschließlich die neue optionale Notengewichtung. Bestehende Elternvorgaben bleiben unverändert; bereits vorbereitete Pakete ohne Noteneinträge behalten ihren bisherigen Planfingerprint. Noten werden über den normalen Familienexport gesichert und mit dem Kind gelöscht; der Wartungslauf hält dieselbe Höchstfrist von 365 Tagen wie für den Lernverlauf ein.

`scripts/deploy.sh` sichert die projektspezifische Proxykonfiguration und vor der Migration die Datenbank einschließlich drainender Worker. Bei einem Fehler nach erfolgter Migration nicht automatisch das Schema zurücksetzen. Kompatiblen Code-Rückweg mit dem gesicherten vorherigen Release und `--rollback-compatible` aktivieren; zusätzliche Spalte/Tabelle stehen lassen. Das vorherige Programm kann weiter mit vorhandenen Accounts und Antworten arbeiten, zeigt die neue Notenverwaltung jedoch nicht. Eine Schema-Rückstufung würde neue Noteneinträge löschen und gehört nicht zum gewöhnlichen Rollback. Keine produktive Rücksicherung ohne separate Wiederherstellungsprüfung und Löschjournalabgleich.

## Bestehender Server

`ssh dorfspy`, `91.99.217.84`, Ubuntu 24.04, vorhandenes Caddy 2.6.2 und PostgreSQL 16. Andere Anwendungen bleiben unverändert. Projektbenutzer `schulpilot`, Datenbank/Rolle `schulpilot` mit lokaler Peer-Authentifizierung, API ausschließlich `127.0.0.1:3240`. Datenbank und Caddy-Verwaltungsport bleiben lokal. Keine kostenpflichtigen Ressourcen bestellt.

`/opt/schulpilot/releases/<id>` enthält Backend, eigenes Virtualenv, Flutter-Web und Deploymentdateien. `/opt/schulpilot/current` ist ein atomar ersetzter Zeiger, `/opt/schulpilot/previous` verweist auf den vorherigen Code. Seine Verwendbarkeit hängt zusätzlich vom Datenbankschema ab. Daten unter `/var/lib/schulpilot`, lokale Grundgeheimnisse in `/etc/schulpilot/environment` (root:schulpilot, 0640), Sicherungsschlüssel `/etc/schulpilot/backup.key` (0600). Veränderbare SMTP-/Firebase-Betriebsgeheimnisse und Provider-Schlüssel können verschlüsselt in der Datenbank liegen; der Master-Key bleibt lokal und muss separat gesichert werden. Entwicklungs-, Hetzner-, SSH- und GitHub-Zugänge werden nicht übertragen. Der Hetzner-Schlüssel bleibt ausschließlich auf dem Entwicklungsrechner.

## Ersteinrichtung und Admin

Eine leere Datenbank öffnet beim ersten Webaufruf den einmaligen Einrichtungsassistenten. Er benötigt den lokal erzeugten Code aus `/var/lib/schulpilot/setup-code.txt`, richtet den Passwort-Admin ohne TOTP ein und speichert Betrieb, Mail, Provider, Grenzen und optionale Push-Konfiguration. Vorhandene Familien/Konten lassen diese Route geschlossen. Lokale Adminanlage/-wiederherstellung, Ablauf/Rotation des Codes und sichere stdin-Automation sind in [INSTALLATION.md](INSTALLATION.md) beschrieben. Providerprüfungen verwenden ausschließlich feste künstliche Inhalte und den vorhandenen unprivilegierten Worker.

## Deployment

Nach Tests und Web-Build aus dem Repository: `bash scripts/deploy.sh`. Das Script legt ausschließlich Projektressourcen an, lädt einen eigenen Release hoch, installiert exakt `requirements.lock`, sichert Caddy und prüft die ergänzte Konfiguration. Bei einer bestehenden Installation erstellt es vor Aktivierung eine neue Projektsicherung und kontrolliert den Diensterfolg. Eigene API und Worker werden vor der Migration angehalten; danach wird nochmals gesichert, damit während des Anhaltens fertiggestellte Antworten und Aufträge enthalten sind. Anschließend werden die Migration ausgeführt, beide Dienste aktiviert und Caddy neu geladen. Healthcheck lokal und anschließend über HTTPS. Die erstmalige Zertifikatsausstellung darf mit begrenzten GET-Wiederholungen abgewartet werden. Änderungen am Datenbankschema benötigen eine zum Rückweg passende Migration; ein Code-Rollback ersetzt keine Datenrücksicherung.

Nach erfolgreichem öffentlichen Healthcheck führt das Deployment
`deploy/prune_releases.py --apply` aus. Die Routine behält ausschließlich die
Ziele von `/opt/schulpilot/current` und `/opt/schulpilot/previous`, prüft die
laufenden SCHULPILOT-Prozesse und bricht bei unbekannten Einträgen oder
Mountpoints ab. Der Standardaufruf ohne `--apply` ist ein Dry-run. Entfernt
werden nur alte immutable Code-/Web-Releases; `/var/lib/schulpilot`, Backups,
Konfigurationen und andere Anwendungen bleiben unberührt. Damit bleibt der
dokumentierte unmittelbare Code-Rückweg erhalten, ohne unbeschränkt viele
historische Kopien auf dem Server anzusammeln.

Die getrennten Wiederherstellungs-Runtimes unter
`/opt/schulpilot/restore-runtimes` haben eine eigene, begrenzte Aufbewahrung:
`deploy/prune_restore_runtimes.py` zeigt ohne Parameter einen Probelauf;
`--apply` erhält höchstens drei abgeschlossene Runtimes, darunter die zum
aktuellen und vorherigen Release gehörenden sowie alle durch Systemd oder
laufende Prozesse referenzierten Stände. Frisch angelegte Runtimes und junge
Vorbereitungen werden vorsichtshalber geschützt. Alte abgebrochene
`.prepare-*`-Verzeichnisse werden nur nach mindestens einem Tag und ohne
Referenz entfernt. Andere Dateien und Sicherungsarchive bleiben unangetastet.
Vor dem Löschen prüft das Werkzeug die laufende Restore-Konfiguration,
Mountpoints und Prozessverweise und hält die Release- sowie Backup-Sperre.
Bei fehlenden Nachweisen oder mehr als drei geschützten Versionen stoppt es;
die Begrenzung ist daher keine Zusage, bei unsicherem Zustand etwas zu löschen.
Der Deploymentabschluss und `schulpilot-restore-retention.timer` führen die
Bereinigung regelmäßig aus. Der Betriebsmonitor meldet einen inaktiven Timer
oder fehlgeschlagenen Bereinigungsdienst, sobald kein Releasewechsel läuft.
Fehlt bei installiertem Timer eine Unit, antwortet systemd nicht rechtzeitig
oder liefert es keinen eindeutigen Status, meldet der Monitor
`restore_runtime_retention_status_unavailable` statt Entwarnung. Ein
ordnungsgemäß geladener, zwischen den Läufen inaktiver Dienst ist normal.
Vor dem Anlegen einer neuen Runtime muss der
Operator ausdrücklich `sudo python3 /opt/schulpilot/current/deploy/prune_restore_runtimes.py --apply --reserve-slot`
ausführen. Der Befehl hält dann höchstens zwei nicht anderweitig geschützte
Stände vor; schlägt die Prüfung fehl, darf keine weitere Runtime angelegt
werden. Unkoordinierte manuelle Kopien oder gerade geschützte Vorbereitungen
können kurzzeitig mehr Platz belegen und werden nicht gewaltsam entfernt.
Im Konflikt zeigt der Probelauf mit `--reserve-slot` die tatsächlich vorhandenen
geschützten Commit-Stände samt Grund: aktuelles oder vorheriges Release,
Systemd-Verweis (auch aus deaktivierten Diensten), laufender Prozess,
ausdrücklicher Schutz oder frische Vorbereitung. Die Ausgabe enthält keine
Unit-Inhalte oder Prozessargumente. Sie ist eine Diagnose, keine Erlaubnis,
aktive oder unbekannte Verweise zu entfernen.
Die Toolausgabe und der aktive Timer ersetzen keine Wiederherstellungsprobe.

Die Caddy-Hauptdatei erhält lediglich `import /etc/caddy/schulpilot.caddy`. Das Fragment übernimmt `/api` einschließlich Unterpfaden; alle anderen Direktlinks fallen auf Flutter `index.html` zurück. Statische Ressourcen kommen vom eigenen Server, ohne externes Flutter-CDN. Let’s Encrypt wird über Caddy ACME HTTP-01 bezogen und automatisch erneuert; HTTP leitet per 308 auf HTTPS. Die bestehende Caddy-Version bleibt erhalten.

Dienste: `schulpilot-api.service`, `schulpilot-worker.service`, `schulpilot-backup.timer`. Automatischer Start und Neustart bei Ausfall; unprivilegierte API/Worker, schreibgeschützter Anwendungscode, geschütztes Home, minimale Fähigkeiten, getrennte Speicherlimits. Keine vollständigen Anfragen/Antworten in Zugriffslogs. `systemctl status`, `/api/health` und `journalctl -u schulpilot-api -u schulpilot-worker` dienen der Diagnose. Ein eigener Prozess-Watchdog und eine unabhängige HTTPS-Prüfung auf dem zweiten Host sind vorbereitet; Einrichtung und tatsächlicher Prüfstand stehen unten beziehungsweise in STATUS.md.

## Rückweg

Sprachrelease **0015 / 1.4.0** ergänzt Tabellen und kompatible Attempt-Spalten,
verändert aber die Bewertung neuer Sprachrunden. Vor jeder Aktivierung sichern
und nur SCHULPILOT anhalten/migrieren. Rückweg auf Code vor 0015 ist nach
Sprachbenutzung kein gewöhnlicher `--rollback-compatible`-Vorgang: neue Jobs
(`vocabulary_import`, `language_project`) und neue Aufgaben dürfen weder an den
alten Worker noch an die alte globale Bewertung gelangen. Aktive Aufträge erst
kontrolliert beenden/abbrechen, Schreibzugriffe stoppen und einen kompatiblen
Korrekturrelease einsetzen. Vor neuer Sprachbenutzung (alle neuen Tabellen leer,
keine neuen Aufträge/Sprachrunden) ist der bisherige gesicherte Rückweg möglich.
Andernfalls Restore nur separat prüfen, Löschjournal abgleichen und neue Belege
erhalten; kein routinemäßiges Schema-Downgrade. Details: LANGUAGE_LEARNING.md.

Aktiven und vorherigen Release prüfen: `readlink -f /opt/schulpilot/current` / `readlink -f /opt/schulpilot/previous`.

Vor einem manuellen Rückweg sicherstellen, dass kein älterer Bereinigungslauf
mehr aktiv ist und bis zum Abschluss kein solcher gestartet wird. Der Marker
des aktuellen Aktivierungsskripts stoppt alte Bereinigungen, die erst nach
seiner Anlage beginnen; er kann einen bereits zuvor erstellten Löschplan nicht
nachträglich sperren. Den Rückweg über das aktuell aktive Skript ausführen,
nicht über eine historische Kopie. Bei einem abgebrochenen Rückweg Marker und
Lease erst nach Prüfung von Prozessen und Releasezustand manuell auflösen.

Bei einer als unterbrochen markierten Aktivierung verweigert das aktuelle
Skript weitere Zeigerwechsel. Abbruchmarkierung und Zeigerwechsel werden durch
dieselbe Sperre geordnet: Wurde der Zeiger kurz vorher schon gewechselt,
bleibt der neue Zeiger bestehen und ist noch kein Abnahmenachweis. Vor der
Migration und dem Dienststart wird die Freigabe erneut geprüft. Ein bereits
gestarteter Systembefehl lässt sich dadurch nicht rückwirkend abbrechen.
Bei unklarem Ausgang Dienste, Schema und Zeiger getrennt prüfen; die
Sperre bleibt zur geordneten Wiederherstellung erhalten.

Am 08.12.2026 wurde dieser Fall mit echten Diensten in einer isolierten
Ubuntu-VM auf Schema `0072` geprüft. Nach dem Stopp von API und Worker
wurde die Loopback-SSH-Verbindung getrennt, der Abbruch regulär vermerkt
und die pausierte Aktivierung fortgesetzt. Die konkurrierenden Versuche
für Staging, Prune und manuellen Rückweg wurden abgewiesen. Der aktive
Zeiger blieb auf dem alten Stand; die Lease, ihr Schutzmarker und die
gestoppten Schreibdienste blieben erhalten. Ein parallel ausgelöster
Backup-Aufbewahrungsdienst endete in der Probe mit Fehler; dessen
Wiederanlauf ist nicht mitabgenommen. Die erhaltene synthetische Monitorablage
enthielt keinen erfolgreichen Restore-Bericht. Der Monitor meldete unter
anderem die fehlende Restore-Probe. Ein separater Test des tatsächlichen
Aufbewahrungs-Einstiegs belegt, dass ein fehlender oder unlesbarer Bericht
keine der künstlichen Sicherungsdateien oder ihrer Begleitdateien verändert.
Das erklärt eine mögliche Sperre in der VM, ersetzt aber nicht das
fehlende Dienstjournal zur exakten Ursache. Dies war kein Test gegen
Produktion und kein Beleg für weitere Abbruchzeitpunkte.

```bash
ssh dorfspy 'python3 /opt/schulpilot/current/deploy/activate.py <vorherige-release-id> --rollback-compatible'
```

Das verwendet denselben Aktivierungsweg, überspringt beim ausdrücklich bestätigten kompatiblen Code-Rollback jedoch die Migration aus dem alten Release. **Nur verwenden, wenn das aktuelle Schema mit dem alten Code kompatibel ist.** Caddy-Sicherungen liegen unter `/etc/caddy/Caddyfile.before-schulpilot-<zeit>`; keine Sicherung einer fremden Anwendung blind zurückspielen. Ein Datenbankupgrade kann bereits erfolgreich committed sein, bevor ein späterer Healthcheck scheitert. Ein automatischer oder manueller Releasewechsel ersetzt dann keine Datenrücksicherung. Migration 0002 ergänzt kompatible Spalten mit Serverdefaults; für inkompatible Migrationen gelten die zusätzlichen Schritte unten.

Nach dem Rückwechsel auch die [getrennte Restore-Umgebung](ROADMAP_RESTORE_RELEASE_2026_12_06.md)
und den Probelauf `python3 /opt/schulpilot/current/deploy/prune_restore_runtimes.py`
prüfen. Der notwendige neuere Restore-Reader kann vom wieder aktiven
Anwendungscode abweichen. Dann verweigert die Bereinigung den Lauf.
Den neueren Reader und beide Umgebungen erhalten. Keine manuelle
Löschung oder Rückstufung des Readers. Die Abweichung im Betrieb
dokumentieren und vor der nächsten Freigabe den zusammenpassenden
Anwendungs- und Restore-Stand sowie die tatsächliche Wiederherstellungsprobe
erneut prüfen. Ein erfolgreicher Healthcheck allein deckt das nicht ab.

Die Aktivierungsvorprüfung verlangt die kanonische Release-Kennung im
veröffentlichten Verzeichnisbaum und prüft dort die Identität von
Verzeichnissen, Web-Einstieg und Backend-Abhängigkeitssperrdatei zweimal:
vor und unter der Releasesperre. Ein unveröffentlichtes Paket, ein Verweis,
unsichere Dateirechte oder ein Austausch beim Sperrwechsel führen zum
Abbruch vor Änderungen an Diensten oder Caddy. Der Test belegt nicht die
vollständige Inhaltsattestierung und ersetzt keinen Test der Aktivierung.

Der vor dem Caddy-Reload ausgeführte lokale API-Check erwartet
`release_id` und den vollständigen `source_commit` aus dem veröffentlichten
`release.json`. Ein alter Release, eine Umleitung oder ein anderer
systemd-Hauptprozess bestätigen die Aktivierung nicht. Das Kernel-
Arbeitsverzeichnis des API-Prozesses muss die ausgewählte Releaseversion
sein; ein umgehängter `current`-Verweis allein reicht nicht. Historische
Pakete ohne passendes Manifest können nicht automatisch aktiviert
werden. Dieser Check ersetzt keine Betriebsprüfung des Workers.

**Aktuelles Fehlerverhalten (06.12.2026):** Hat die Aktivierung versucht, API
und Worker anzuhalten, oder könnten bereits neue Schreiber laufen, versucht
der Fehlerpfad erneut, die betroffenen Dienste zu stoppen. Ein unverändertes
Schema und eine erfolgreiche Stoppanforderung beweisen nicht, dass alle
Schreiber beendet sind. Der Fehlerpfad startet deshalb keinen alten Dienst
automatisch und schaltet den Releasezeiger nicht zurück. Er versucht, die
betroffenen Caddy-Dateien zurückzusetzen und Caddy neu zu laden; auch hier
muss der Erfolg geprüft werden.

Vor einem manuellen Neustart muss die verantwortliche Betriebsperson den
tatsächlichen Releasezeiger, die geladenen Dienste, alle Projekt-Schreiber,
Schema und Datenstand, Timer sowie den passenden geprüften Rückweg
abgleichen. Bei fehlendem Nachweis nicht neu starten und keine Datenbank
aus einer isolierten Diagnose freigeben. Die lokalen Fehlertests simulieren
die Prozesssteuerung; sie sind kein Nachweis eines echten Rückwegs.

Migration 0007 ergänzt kompatible Spalten und die private Lernbegleitung. Vor dem ersten Upgrade sichern. SQLite verwendet direkte additive Spaltenänderungen; ein Tabellenneuaufbau bei aktiven Fremdschlüsseln würde Antwortdaten gefährden und wird vermieden. Vor einem Rückweg auf Code ohne `coaching.py` die SCHULPILOT-API anhalten und den Worker seine laufenden Coach-Aufträge beenden lassen. Mit `SELECT count(*) FROM jobs WHERE kind='coach' AND status IN ('queued','running');` in der privaten Projektdatenbank prüfen, dass keine solchen Aufträge mehr offen sind. Erst dann den kompatiblen Code-Rollback ausführen; kein gewöhnliches Schema-Downgrade. Andernfalls könnte alter Worker-Code neue Auftragstypen falsch behandeln.

Migration 0009 ergänzt Verkauf und künstliche Push-Testfreigaben. Gewöhnliche Korrekturen zwischen aktuellen 0009-Releases benötigen keinen Schema-Downgrade. Ein Rückweg auf Code vor 0009 ist nach kommerzieller Aktivierung nicht als gewöhnlicher kompatibler Rollback zulässig: alter Code kennt weder bezahlte Laufzeiten noch deren Zugangssperren. Erst Verarbeitung pausieren und einen getrennt geprüften Daten-/Code-Rückweg unter Erhalt der Zahlungsbelege und Löschabgleiche vorbereiten. `alembic downgrade` würde neue Belege/Testfreigaben löschen und ist kein normaler Betriebsrückweg.

### Inkompatible Grenze 0008

Migration **0008 entfernt `users.totp_secret` und `users.totp_last_step`**. Code aus `c7b1f88` oder einem anderen Stand vor 0008 erwartet diese Spalten; `--rollback-compatible` ist dafür ausdrücklich ungeeignet. Die Migration erhält bestehende Passworthashes und Kinder-/Familiendaten, widerruft aber alte Adminsitzungen. Bestehende Konten/Familien schließen den Erstaufruf-Wizard bereits beim Upgrade.

Vor dem Upgrade eine neue verschlüsselte Sicherung erfolgreich erstellen und den Release sowie den Sicherungszeitpunkt festhalten. Für einen Rückweg über diese Grenze:

1. Neue SCHULPILOT-Schreibzugriffe und Anbieterprüfungen verhindern; eigene API anhalten, laufende Arbeiten kontrolliert beenden und den eigenen Worker stoppen. Andere DorfSpy-Dienste weiterlaufen lassen. Aktuellen Stand zusätzlich sichern.
2. Eine zum alten Release passende Sicherung zuerst in einer **separaten Datenbank** wiederherstellen. Neuere Migrationen dort nicht automatisch ausführen. Das aktuelle authentifizierte Löschjournal mit dem dokumentierten Werkzeug abgleichen; Sitzungen/Einmallinks widerrufen, Kosten-/Kontingentstand und seit dem Backup neu entstandene Daten prüfen. Fehlende neuere Datensätze nicht als unverändert wiederhergestellt ausgeben.
3. Alten Code gegen diese getrennte Datenbank und passende Uploadkopien prüfen. Die wiederhergestellten TOTP-Geheimnisse gehören zum alten Stand; erforderliche lokale Adminwiederherstellung ausdrücklich testen. Einrichtung, Providerzugänge und nach dem Backup geänderte Rechte ebenfalls prüfen.
4. Erst den konkret geprüften Daten-/Codekombinationsstand im Wartungsfenster aktivieren und HTTPS-/Rollen-/Lernprüfungen ausführen. Keine automatische produktive Überschreibung durch ein Restore-Prüfprogramm.

Ein Schema-Downgrade auf 0007 erzeugt nur leere TOTP-Spalten und stellt entfernte Zweitfaktoren nicht wieder her. Es ist kein gleichwertiger Rückweg auf den alten Adminbetrieb. Für gewöhnliche Fehler bevorzugt eine korrigierte aktuelle Version einsetzen. Der allgemeine regelmäßige Restorecheck migriert absichtlich auf den aktuellen Stand; für einen alten Release muss die getrennte Rückwegprobe deshalb ausdrücklich das alte Schema beibehalten.

## Sicherungen und Wiederherstellung

### Rückweg über Mindestlernziele (17.10.2026)

Die Änderung benötigt keine Schema-Migration; gespeicherte Minutenwerte bleiben unverändert. Alter Code interpretiert sie wieder als Obergrenzen und kennt die neue Zeit-Baseline nicht. Ein Rückweg würde daher freiwilliges Weiterlernen wieder sperren und die neue Zeitmessung beeinträchtigen. Bevorzugt vorwärts korrigieren. Falls ein Code-Rückweg unvermeidbar ist, eigene laufende Aufträge kontrolliert beenden lassen und sichern; über die wieder eingeführten Lernbeschränkungen ausdrücklich entscheiden. Keine Lernverläufe, beantworteten Aufgaben oder historisch erfassten Sekunden zurücksetzen und keine alte Gesamtdatenbank über neue Daten spielen. Konfiguration von KI-Provider und Reasoning bleibt beim Codewechsel erhalten.

### Rückweg über die Codex-Denkstufe (0013)

Migration 0013 ergänzt nur `provider_config.reasoning_effort` mit dem bisherigen Wert `medium`; keine Quelle, Antwort, Konfigurationsrevision oder Freigabe wird dabei zurückgesetzt. Die Spalte beim gewöhnlichen Code-Rückweg erhalten. Alter Backend-/Workercode kennt die Auswahl nicht und verwendet stets `medium`. Deshalb bei einer später gewählten anderen Denkstufe nicht unbemerkt zurückrollen: Zuerst neue Aufträge unterbinden, eigene laufende Aufträge beenden lassen und eine aktuelle Sicherung erstellen. Eine ausdrücklich gewählte, katalogkompatible `medium`-Konfiguration unter dem neuen Code speichern und regulär prüfen oder einen korrigierten neuen Release verwenden. Erst bei nachvollziehbar passender Modell-/Denkstufenkonfiguration den alten Code aktivieren. Keine alte Gesamtdatenbank über neuere Familienverläufe zurückspielen und keine Modell-/Kostenlimits für den Rückweg stillschweigend ändern.

### Rückweg über die Hintergrundvorbereitung (0012)

Migration 0012 ergänzt `school_days.preparation` additiv. Kein gewöhnliches Schema-Downgrade durchführen: Die gespeicherten Bearbeitungsstände gehören zu den privaten Familienverläufen. Vor einem Code-Rückweg auf 0011 zuerst die eigene API für neue Vorbereitungen sperren, den neuen Worker seine aktuellen Anbieteraufrufe beenden lassen und eine aktuelle verschlüsselte Sicherung erstellen. Offene `jobs` mit `payload.preparation_id` dürfen nicht von einem alten Worker bearbeitet werden, weil dieser die zusätzliche Auftragssitzungsprüfung nicht kennt. Diese Aufträge unter dem neuen Code kontrolliert beenden oder vor einem Rückweg ausdrücklich sicher abbrechen; Kosten/Reservierungen dabei erhalten. Ebenso laufende `school_days.preparation.status=processing` prüfen und ihren Zwischenstand dokumentieren. Erst wenn kein solcher Auftrag mehr offen ist, den vorherigen kompatiblen Code aktivieren. Die zusätzliche JSON-Spalte und inzwischen gespeicherte Seiten/Antworten erhalten; nie die ganze Datenbank auf einen älteren Sicherungsstand überschreiben.

Täglich ca. 02:40 UTC mit bis zu fünf Minuten Zufallsverzögerung: PostgreSQL-Custom-Dump plus private Uploads, authentifiziert mit AES-256-GCM verschlüsselt, nur root-lesbar unter `/var/backups/schulpilot`, Rotation nach 14 Tagen. `systemctl start schulpilot-backup.service` löst eine Sicherung aus. Erfolgreiche One-shot-Dienste stehen anschließend regulär auf `inactive (dead)`; `Result=success` und `ExecMainStatus=0` prüfen.

**Dorfspy-Installation, 31.10.2026:** Der Backup-Pfad ist ein eigenes Hetzner-Volume. `/etc/schulpilot/backup-volume.uuid` bindet die Backup-, Restore- und Offsite-Zugriffskette an dessen UUID; die gemeinsame Betriebssperre liegt außerhalb des Volumes unter `/run/lock/schulpilot-backup-operations.lock`. Dienste bei einer fehlenden oder abweichenden Einhängung nicht durch Entfernen der UUID-Datei freigeben. Vor Wartung Offsite-Timer und laufende Übertragung geordnet anhalten, Backup-/Restore-Timer koordinieren und die ausschließliche Betriebssperre halten. Die frühere fstab-Kopie ist erhalten. Der alte Ordner auf der Systemplatte wurde erst nach erfolgreichem Backup, isoliertem Restore, Offsite-Abgleich und erneutem Datei-für-Datei-Vergleich entfernt; für eine Rückkehr sind ein aktueller Abgleich, Löschjournalprüfung und ein separater Restoretest erforderlich. Hetzner-Server-Backups enthalten angehängte Volumes nicht; der getrennte Offsite-Abgleich bleibt erforderlich.

```bash
/opt/schulpilot/current/venv/bin/python decrypt_backup.py \
  /var/backups/schulpilot/<backup>.tar.enc \
  --key-file /etc/schulpilot/backup.key --output /geschuetzter-pfad/restore.tar
```

`scripts/decrypt_backup.py` prüft den Authentifizierungstag vollständig, bevor die fertige Archivdatei bereitsteht. In einem root-geschützten Verzeichnis entpacken. Zunächst in eine **getrennte Testdatenbank** mit `pg_restore --no-owner --no-acl` laden, Schema und Datensätze prüfen. Vor produktiver Rücksicherung API/Worker stoppen, aktuelle Daten sichern, Löschungen seit Backup abgleichen, dann gezielt Datenbank/Uploads zurückspielen. Kein automatisches Überschreiben der Produktion.

Geprüft wurden Verschlüsselung/Entschlüsselung sowie `pg_restore` in `schulpilot_restore_test`. Serverkopien bleiben lokal verschlüsselt. Zusätzlich unterstützt der unten beschriebene Pull auf den unabhängigen Entwicklungsrechner verschlüsselte Offsite-Kopien; der neue Wiederherstellungsweg gleicht das aktuelle authentifizierte Löschjournal ab. Lokale Wiederherstellungsgeheimnisse wurden außerhalb des Repositorys unter `~/.local/share/schulpilot-recovery/` mit 0600 gesichert; sicher und getrennt vom Backup verwahren.

## DNS

Autoritative Server: hydrogen.ns.hetzner.com, oxygen.ns.hetzner.com, helium.ns.hetzner.de. Zuständig war die Hetzner-Cloud-API `api.hetzner.cloud/v1`, Zone `dorfspy.de` (Primary). Ein eigener A-RRset `schulpilot` fehlte trotz bereits passender öffentlicher Auflösung. Angelegt wurde ausschließlich `schulpilot/A` → `91.99.217.84`, TTL 300. Kein CNAME-Konflikt, keine Nameserver- oder sonstigen DNS-Änderungen. Autoritativer Server und öffentlicher Resolver wurden nachher geprüft.


## Historisch: APK, SMTP und kostenlose KI-Tests

Der damalige Teststand verwendete die APK `artifacts/schulpilot-0.1.0-test.apk`.
Der aktuelle signierte Direct-Build verwendet stattdessen
`artifacts/schulpilot-android.apk`; Version, Signierer und Hash werden anhand
der tatsächlichen Datei und des jeweiligen Releasevertrags geprüft. Caddy
liefert `/downloads/*` als Datei ohne SPA-Fallback aus.

Gmail-SMTP wurde nach ausdrücklichem Auftrag aus dem vorhandenen verschlüsselten Merchagent-Mailtresor in die separate geschützte SCHULPILOT-Umgebung übernommen. TLS-Zertifikate werden geprüft. Der Read-only-IMAP-Test sucht nur die zufälligen eigenen Testaliase und liest mit BODY.PEEK; er ändert keine anderen Nachrichten oder Merchagent-Einstellungen. `scripts/mail_smoke.py --browser` prüft echte Zustellung, Übernahme des Link-Codes und Neuladen der drei Flutter-Formulare, Registrierung, Einladung, Wiederherstellung, Rechteentzug und Bereinigung. Zugangsdaten und Mail-Links werden nicht ausgegeben. Verwendet explizit autorisierte TEST_IMAP_USER/PASSWORD nur in der Prozessumgebung oder die bereits geschützte lokale Projektdatei `~/.local/share/schulpilot-operations/monitor.env`. Browsergeheimnisse werden ausschließlich über stdin übergeben. Benötigt die fixierten QA-Abhängigkeiten aus `qa/`.

E-Mail-Codes bleiben im URL-Fragment `#token=…`, damit sie nicht in HTTP-Zugriffsprotokollen oder Referrer-Headern erscheinen. Der Flutter-Pfadrouter muss dieses Fragment mit `PathUrlStrategy(..., true)` erhalten. Bestätigung, Einladung und Wiederherstellung übernehmen es aus `GoRouterState.uri`; beschädigte Links dürfen keine alten Codes weiterverwenden.

Historisch war OpenRouter Free als Standard beauftragt und freigegeben:
[AI_STANDARD.md](AI_STANDARD.md). Die spätere Betreiberentscheidung für den
bezahlten OpenRouter-Modellmix ist in
[OPENROUTER_ACTIVATION_2026_10_20.md](OPENROUTER_ACTIVATION_2026_10_20.md)
dokumentiert. `configure-free-standard` und `configure-free-tests` können die
aktive Route beziehungsweise Freigabe verändern und dürfen nicht allein wegen
dieses historischen Abschnitts ausgeführt werden. Die tatsächlich eingestellte
Providerrevision und den Notfallstopp vor jeder Änderung prüfen.

Google-Play-/Push-Konfiguration: [GOOGLE_PLAY_PUSH.md](GOOGLE_PLAY_PUSH.md). Dienstkonten nie ins Web oder AAB einbetten. Nach Änderungen an geschützten Umgebungsdateien die private Wiederherstellungskopie aktualisieren und verschlüsselt außerhalb des Hosts sichern.


## Ausbau: Offsite, Löschabgleich und Betriebsprüfungen

Auf dem autorisierten unabhängigen Entwicklungsrechner:

```bash
python3 scripts/install_local_ops.py
systemctl --user start schulpilot-offsite.service
systemctl --user start schulpilot-watch-public.service
```

Die Installation kopiert ausschließlich die kleinen Betriebsprogramme nach `~/.local/share/schulpilot-operations/` und legt vier eigene User-Units an. Sie verändert keine fremden Timer. Linger muss für Betrieb ohne angemeldete Sitzung aktiv sein. Der Offsite-Pull nutzt den bereits autorisierten SSH-Alias `dorfspy`; diese SSH-Rechte werden nicht auf den App-Server oder an einen KI-Worker übertragen.

Bei Umstellung auf den identitätsgebundenen Offsite-ACK müssen Serverprogramme und unabhängiger Pull koordiniert aktualisiert werden: zuerst das zusammengehörige Serverrelease und eine neue Sicherung mit Journalstatus bereitstellen, anschließend `scripts/install_local_ops.py` auf dem unabhängigen Rechner aktualisieren. Das Installationsskript startet den Pull unmittelbar. Der frühere Aufruf `--ack` ohne Archivname und SHA-256 wird abgewiesen; ein altes Pullprogramm meldet deshalb einen Fehler und darf nicht als erfolgreich gelten. Der neue Pull quittiert nur das tatsächlich auf Größe/SHA-256 geprüfte, beim ACK noch jüngste Archiv. Backup-Veröffentlichung und ACK verwenden dazu dieselbe Sperre. Ein neuer Backupstand während der Übertragung führt zu einem sichtbaren Fehler; vor einem weiteren Pull ist der Quittungszustand wie unten beschrieben abzugleichen. Historische Archive bleiben unverändert entschlüsselbar; ohne neue Statusdatei ist ihr Journalstatus unbekannt und sie erhalten keine neue Offsite-Quittung.

Bei einem abgelehnten ACK oder sonstigen regulären Übertragungsfehler wird der zuvor vorhandene Offsite-Journalsnapshot wiederhergestellt und `last-success.json` nicht aktualisiert. Ab Beginn des ACK bleibt bei jedem Fehler, auch einem Timeout oder lokalem Schreibfehler nach erfolgreichem ACK, `.erasure-ledger.pending` zur Betreiberprüfung bestehen: Der Server könnte die Quittung bereits gespeichert haben. Die Verschlüsselung und Struktur des übertragenen Snapshots beweisen dabei nicht dessen lückenlosen Inhalt. Ein Prozess- oder Rechnerabbruch mitten im Wechsel kann außerdem `.erasure-ledger.previous` hinterlassen; weitere Pulls stoppen mit einem ausdrücklichen Hinweis. Diese Dateien nicht ungeprüft löschen. Der Betreiber muss die verfügbaren verschlüsselten Kopien, den lokalen Erfolgsmarker, das serverseitige ACK und die mögliche Zeitlücke vergleichen und den verwendbaren Stand bewusst bestimmen. Zwischen dem serverseitig gespeicherten ACK und dem lokalen Erfolgsmarker ist kein atomarer Abschluss über beide Rechner möglich; ein währenddessen eintretender Absturz kann kurzzeitig einen zu neuen Servermarker hinterlassen. Der unabhängige Host muss deshalb ebenfalls auf ausbleibende erfolgreiche Pulls überwacht werden; weder ein einzelner Marker noch die vorhandene Rückfallkopie ersetzt einen Wiederherstellungstest.

**Gezielte Ausnahme bei neuerem Backup:** Der zusammengehörige aktuelle Server und Pull-Client unterstützen ein enges Ablehnungsprotokoll: Wenn unter der Serversperre ein neueres Backup festgestellt wird, bevor ein ACK geschrieben wurde, sendet der Server Status 75 und ausschließlich `offsite_ack_rejected_backup_changed_v1` auf stderr. Nur bei genau dieser vollständigen Antwort stellt der Client den alten Snapshot wieder her, entfernt den beginnenden Transaktionsmarker und meldet den Lauf als fehlgeschlagen; der nächste Timerlauf kann regulär erneut prüfen. Timeout, SSH-Abbruch, andere Fehler oder zusätzliche Ausgaben bleiben mehrdeutig und erfordern wie bisher den Journalabgleich. Der Serverwechsel erfolgt zuerst, danach wird der unabhängige Client bei beendetem Pull gezielt und atomar aktualisiert. Ein alter Client behandelt auch die neue Ablehnung weiter konservativ als ungeklärte Transaktion; ein neuer Client behandelt Fehler älterer Server ebenso konservativ. Die lokale Unit mit ihrer tatsächlich benötigten Transferzeit nicht durch einen unkoordinierten Installerlauf überschreiben.

Ziel: `~/.local/share/schulpilot-offsite/`, 0700, Dateien 0600. Nur authentifiziert verschlüsselte Backups und ein gesondert verschlüsselter aktueller Löschjournal-Snapshot werden kopiert. Größe/SHA-256 der Backupdateien werden geprüft. Vorhandene beschädigte Dateien werden nicht still überschrieben. Aufbewahrung auch offsite höchstens 14 Tage. Alle 15 Minuten aktualisieren; der zweite Rechner muss dazu erreichbar und eingeschaltet sein. Das ist ein zweiter physischer Host, keine zusätzlich bestellte Cloudressource.

Die beiden lokalen User-Timer für Offsite und öffentliche Überwachung erhalten neben dem Start nach dem Booten auch einen eigenen initialen Start nach Aktivierung des Timers. So ist beim Start des User-Managers ein nächster Lauf vorgesehen, selbst wenn noch kein vorheriger Dienststart als Bezug für das Wiederholungsintervall existiert. `Persistent=true` ist bei den monotonen Zeitangaben kein Nachweis für einen nachgeholten Lauf. Im Betrieb zusätzlich `systemctl --user list-timers --all` sowie den tatsächlichen Dienst- und Abgleichstatus prüfen; `active (elapsed)` ohne nächsten Termin belegt keine laufende Überwachung oder Sicherung. Nach einem Neustart wurde dieser Zustand bei beiden Timern beobachtet; der genaue Auslöser dieses Einzelfalls ist nicht abschließend geklärt. Der zusätzliche Aktivierungstermin behebt weder einen abgeschalteten User-Manager noch fehlende Netzwerkverbindung oder Fehler während eines Pulls.

Der tägliche Datenstand hat einen Sicherungsabstand von ungefähr 24 Stunden. Das externe Löschjournal wird beim verfügbaren zweiten Host alle 15 Minuten aktualisiert. Bei Wiederherstellung ist das aktuellste erreichbare Journal zu verwenden; eine mögliche Lücke nach dem letzten erfolgreichen Abgleich muss vor erneuter Datenfreigabe geprüft werden. Keine automatische produktive Rücksicherung.

Löschanforderungen für Accounts, Familien, Kinder, Materialien und entzogene Mitgliedschaften werden mit der eigentlichen Änderung in einer DB-Outbox gespeichert. Nach Commit schreibt die App ein HMAC-authentifiziertes Journal außerhalb der Datenbank; der Worker veröffentlicht liegengebliebene Einträge erneut. Doppelte Journal-IDs sind unschädlich. Keine Namen oder Lernantworten im Journal; nur zufällige IDs, Bereich und Zeitpunkt. Aufbewahrung 35 Tage, damit alle erlaubten 14-Tage-Sicherungen abgedeckt sind. Der separate Master-Key zur Prüfung muss zusammen mit der geschützten Umgebung erhalten bleiben; eine Schlüsselrotation benötigt einen geplanten Journal-/Datenübergang.

Wiederherstellungsprobe:

```bash
ssh dorfspy 'systemctl start schulpilot-restore-check.service'
ssh dorfspy 'systemctl show schulpilot-restore-check.service -p Result -p ExecMainStatus'
```

Der Dienst authentifiziert die letzte Sicherung, entpackt nur in ein privates temporäres Verzeichnis, erstellt eine zufällig benannte separate PostgreSQL-Testdatenbank, migriert diese gegebenenfalls auf den aktuellen Stand und gleicht das aktuelle signierte Journal ab. Alte Sitzungen und Zugangstokens werden widerrufen; KI bleibt im rückgesicherten Teststand per Notfallstopp gesperrt. Entfernte Bildpfade werden auch aus der Testkopie gelöscht. Danach wird ausschließlich diese neu erstellte Testdatenbank entfernt. Die produktive DB wird nicht überschrieben. Automatische Wiederholung sonntags ca. 03:30 UTC. Geschützter letzter Bericht: `/var/backups/schulpilot-monitor/restore-check.json`.

Da eine ältere Sicherung einen zwischenzeitlichen Widerruf der Elternfreigabe
für Kinder-Push nicht kennt, setzen beide Abgleichpfade die Kinderfreigabe nach
geprüftem Löschjournal vorsorglich zurück und entfernen sämtliche restaurierten
Geräteregistrierungen. Betroffene Vorgabenrevisionen werden erhöht. Eltern
müssen nach einer tatsächlichen Wiederherstellung Push neu erlauben und Geräte
ausdrücklich erneut aktivieren. Bereits an Firebase übergebene Nachrichten
können nicht zurückgeholt werden. Der Schutz gilt erst, wenn auf Server und
Offsite-Rechner eine passend aktualisierte Restore-Runtime eingesetzt wird.
Lokale Regressionen prüfen beide tatsächlichen Abgleich-Einstiegspunkte mit
künstlichen SQLite-Snapshots und separaten Datenbanken eines isolierten
PostgreSQL-Testclusters, einschließlich ungültigem Journal. Die Tests der
eingebetteten Wiederherstellungslogik überspringen Migrationen ausdrücklich;
sie belegen weder eine produktive Rücksicherung noch eine PostgreSQL-Migration.
Eine weitere lokale Prüfung rekonstruiert einen künstlichen 0046-Stand durch
Entfernen der neuen Spalte aus dem aktuellen Testschema. Ein tatsächlicher
PostgreSQL-Dump wird in eine zweite Testdatenbank eingespielt; erst dort laufen
die echte 0047-Migration und der Restoreabgleich. Der Offline-CLI-Einstieg
lehnt den nicht migrierten Stand vor Änderungen ab. Dies prüft kein historisches
Produktionsbackup und nicht alle denkbaren älteren Schemastände.

**Bestandsinstallation dorfspy, geprüft am 05.11.2026:** Die automatische
Probe verwendet über das Systemd-Drop-in `90-retention-runtime-06b7301.conf`
die separate, schreibgeschützte Runtime zum Quellstand `06b7301`; der
Offsite-Client besitzt eine entsprechende getrennte Runtime. Vor dem Wechsel
wurden deren Dateien und Abhängigkeiten sowie künstliche Restorefälle geprüft.
Vor und nach Release `1.38.98+253` lief eine echte Probe mit getrennter
PostgreSQL-Datenbank erfolgreich; nach dem Release folgte ein bestätigter
Offsite-Abgleich. Ein Anwendungsrollback darf diese Runtime nicht still auf
einen älteren Stand zurücksetzen. Künftige Änderungen an Schema, Journal oder
Aufbewahrung erfordern eine abgestimmte, vorab getestete Aktualisierung beider
Runtimes und anschließend eine erneute tatsächliche Restoreprobe. Andere
Installationen übernehmen diese hostbezogene Einstellung nicht automatisch.

Nach erfolgreicher Journalprüfung wenden die automatische Probe und
`scripts/reconcile_restore.py` den bestehenden strikten 365-Tage-Cutoff für
Nachrichten, Tutor- und Schulbuddy-Gespräche sowie Eltern-Lernrückblicke anhand
der geprüften Wiederherstellungszeit erneut an. So bleiben diese seit der
Sicherung regulär abgelaufenen Datensätze nicht allein wegen der Rücksicherung
erhalten. Der Offline-Abgleich migriert das Schema nicht: Fehlen benötigte
Tabellen, scheitert er und rollt die Datenbanktransaktion zurück; die isolierte
Kopie muss vor einem erneuten Abgleich auf einen kompatiblen Stand migriert
werden. Die automatische Probe migriert ihre separate Datenbank vor dem
Abgleich. Ein Cutoff belegt weder die Vollständigkeit noch die Aktualität des
Löschjournals oder die Entfernung anderer Datenarten.

Die bestehende Tutor-Verknüpfung löscht per Datenbank-Kaskade jüngere Antworten,
wenn deren älterer Vorgänger abläuft. Schulbuddy speichert die Vorgänger-ID
ohne diese Kaskade: Ein jüngerer Eintrag bleibt erhalten, eine Fortsetzung über
den abgelaufenen Vorgänger wird mit 409 abgelehnt. Die Fristprüfung garantiert
daher nicht, dass jede frühere Gesprächskette fortgesetzt werden kann.

Der Monitor meldet fehlende, beschädigte, unvollständige oder über 14 Tage alte Berichte sowie einen fehlgeschlagenen Wiederherstellungsdienst mit neutralen Fehlercodes. Nur bei erstmaliger Anlage der Installationsumgebung beginnt eine einmalige Frist von 14 Tagen für den ersten Bericht; der geschützte Zeitanker `restore-setup-started` wird beim erfolgreichen Bericht entfernt und bei Updates nicht erneuert. Ein fehlender oder ungültiger Zeitanker gewährt keine Frist. Während der Frist bleiben fehlerhafte Berichte und Dienstfehler meldepflichtig. Der Monitor gibt die noch ausstehende Erstprüfung als `restore_rehearsal_initializing` aus; sie ist kein Nachweis einer erfolgreichen Wiederherstellung. Bei Bestandsinstallationen ohne Bericht oder bei Verlust des Zeitankers muss die Probe zeitnah ausgeführt und die Ursache geprüft werden; Zeitanker nicht zur Alarmunterdrückung neu anlegen.

Die Wiederherstellungsprobe verlangt eine vorhandene, lesbare aktuelle Journaldatei. Fehlt sie, scheitert die Probe, statt ein leeres Journal anzunehmen; der Dienstfehler ist vom Monitor zu melden. Berichte älterer Versionen ohne `erasure_journal_present` gelten als unvollständig, bis eine neue Probe gelingt. Bei einer Installation ohne bisherige Löschungen muss der Betreiber den Zustand vor einer Initialisierung ausdrücklich prüfen; eine neu angelegte leere Datei belegt für sich weder das Fehlen früherer Löschungen noch die Vollständigkeit des Journals. Auch erfolgreiche Einzelsignaturen beweisen nicht, dass keine Zeilen verloren gingen.

Backup, Offsite-Export und Wiederherstellungsprobe lesen das Journal unter der stabilen `.erasure-ledger.lock`, die auch Schreibvorgänge und Rotation verwenden. Diese Sperrdatei wird von den lesenden Root-Diensten nur lesend geöffnet; sie wird durch die Sicherung nicht angelegt. Bei fehlendem oder nicht lesbarem Journal beziehungsweise fehlender Sperrdatei wird die Datenbanksicherung weiterhin verschlüsselt gespeichert, aber mit Status `missing` beziehungsweise `unavailable` und einer Warnung versehen; der Monitor meldet `backup_journal_unavailable`. Der Offsite-Journalexport scheitert vor der Ausgabe von Chiffretext, und ein alter Snapshot bleibt erhalten. Die Datei `<Backupname>.journal.json` und das Manifest innerhalb der Sicherung dokumentieren ausschließlich, ob ein Snapshot enthalten war. `present` ist weder ein Nachweis gültiger Signaturen noch lückenloser Löschungen. Bei fehlender Datei oder ungeklärter Historie darf der Betreiber nicht einfach ein leeres Journal erzeugen, um den Alarm zu beseitigen. Die vorhandenen Systemd-Sandboxen bleiben unverändert: die Sicherung schreibt nur unter `/var/backups/schulpilot`, die Restoreprobe nur unter `/var/backups/schulpilot-monitor` und beide lesen den Datenpfad.

Bei einer unvollständigen Sicherung bleibt das verschlüsselte Archiv für die
Fehleranalyse erhalten, der Sicherungsdienst meldet jedoch einen Fehler. Eine
Release-Freigabe verlangt zusätzlich zum erfolgreichen, nach dem Stoppen der
Writer gestarteten Dienst einen eindeutigen Abschlussbeleg seiner konkreten
systemd-Invocation und dessen passende vorhandene Archiv- und Journalstatus-
Datei. Das schützt auch den Übergang von älteren Dienstversionen, die bei
fehlendem Journal noch Erfolg meldeten. Ein fehlender Journalbeleg, nicht
verfügbares `journalctl`, ein geänderter Invocation-Stand oder widersprüchliche
Dateien stoppen die Freigabe vor Migration und Versionswechsel. Der Beleg
ersetzt keine authentifizierte Wiederherstellungsprobe und beweist weder die
Signatur noch die Vollständigkeit des Löschjournals.

`scripts/reconcile_restore.py` bietet denselben ID-Abgleich für eine ausdrücklich separat benannte Datenbank mit Suffix `_restore_test`. Bei PostgreSQL kann `?dbname=...` den im Pfad geprüften Namen überschreiben; `dbname`, `database`, `service`, `servicefile`, doppelte Parameter und andere zusätzliche Verbindungsoptionen sind deshalb nicht erlaubt. Ausschließlich der vorhandene lokale Socketparameter `?host=/var/run/postgresql` bleibt zugelassen, beispielsweise bei `postgresql+psycopg:///beispiel_restore_test?host=/var/run/postgresql`. PostgreSQL muss vor jeder Datenänderung den angeforderten Namen über `current_database()` bestätigen. SQLite benötigt eine bereits vorhandene reguläre Datei mit passendem Suffix, die weder ein Symlink noch mehrfach hart verlinkt ist; nach dem Verbinden wird der Dateipfad nochmals geprüft. Falls eine Installation andere Verbindungsoptionen benötigt, muss die sichere getrennte Verbindung vorab auf anderem geeigneten Weg eingerichtet und unabhängig geprüft werden; die URL-Prüfung darf nicht umgangen werden.

Nach erfolgreicher Journalprüfung entfernt der Wiederherstellungsabgleich Nachrichten, deren 365-Tage-Frist bereits abgelaufen ist; ein älteres Backup kann sie sonst erneut einspielen. Der Offline-Aufruf verlangt dafür `--retention-as-of` mit einem ausdrücklich geprüften UTC-Unixzeitstempel einer vertrauenswürdigen Uhr. Der Wert darf höchstens 24 Stunden hinter und fünf Minuten vor der lokalen Uhr liegen; diese Plausibilitätsgrenze bestätigt die Richtigkeit keiner der beiden Uhren. Die Uhr eines unabhängigen Rechners darf nicht ungeprüft verwendet werden: Eine vorgehende Uhr kann Nachrichten vorzeitig löschen. Die automatische Serverprobe prüft vor der Bereinigung mit `timedatectl` den Systemd-Synchronisationsstatus und scheitert bei fehlendem, negativem oder unlesbarem Status; dies ersetzt keine unabhängige Zeitquellenprüfung. Diese Regel schützt ausschließlich abgelaufene Nachrichten, nicht andere unbelegte Einzel-Löschungen oder Datenarten. Eine spätere erneute Übermittlung eines alten Nachrichtenschlüssels nach der Löschung ist damit nicht ausgeschlossen. Auch nach einem Anwendungs-Rollback muss eine Restore-Laufzeit verwendet werden, die diese Bereinigung unterstützt; alte Werkzeuge bieten diesen Schutz nicht.

Dieses Suffix und die Zielprüfungen sind nur Schutzprüfungen und beweisen nicht, dass die angegebene Datenbank vom produktiven Betrieb getrennt ist. Der Betreiber muss Datenbankserver, Datenbank, Zugang und Dateisystem vor dem Aufruf unabhängig prüfen und konkurrierende Änderungen an den Pfaden ausschließen. Das Tool lehnt das Standard-Uploadverzeichnis und das über `DATA_DIR` in seiner eigenen Umgebung konfigurierte Uploadverzeichnis samt Unter-/Oberverzeichnissen und aufgelösten Pfad-Aliasen ab. Ein abweichendes Datenverzeichnis muss dem Tool über `DATA_DIR` bekannt gemacht werden; auch diese Prüfung ersetzt nicht die unabhängige Prüfung einer separaten Dateikopie. Vor einer tatsächlichen Aktivierung zusätzlich Aufbewahrung, aktuelle Lösch-/Rechteänderungen, Zugangsgeheimnisse und den Verbrauch seit Backup prüfen. Alte Sitzungen, Einladungs-/Wiederherstellungstokens und ein alter Kostenstand dürfen nicht unbemerkt wieder gültig werden.

`schulpilot-monitor.timer` prüft alle fünf Minuten ausschließlich die eigenen Dienste, API, Worker-Lebenszeichen, festhängende Jobs, unveröffentlichte Löschanforderungen, Sicherungsalter, Wiederherstellungsprobe und freien Speicher. `/api/admin/operations` zeigt Inhalts-freie Summen, ausschließlich nach Admin-Anmeldung. Die unabhängige User-Unit `schulpilot-watch-public.timer` prüft öffentliches HTTPS und die Frische der Offsite-Kopie auch bei Ausfall des App-Hosts.

Die Speicherwarnung verwendet den für normale Nutzer verfügbaren Platz und berechnet den Belegungsanteil aus `used / (used + free)`; für Root reservierte Dateisystemblöcke verfälschen den Grenzwert dadurch nicht. Sie meldet `disk_space` bei über 90 % nutzbarer Belegung oder weniger als 1 GiB freiem Platz. Eine isolierte Regression deckt reservierte Blöcke und Grenzwerte ab. Eine Warnung ersetzt weder Kapazitätsplanung noch eine Prüfung des Wachstumstrends; die tatsächliche Auslastung und Alarmzustellung müssen am jeweiligen Betriebsstand gesondert geprüft werden.

Die private Betriebsübersicht und das lokale Operations-CLI enthalten zusätzlich
`oldest_queued_seconds` und `oldest_running_seconds`: das Alter des jeweils
ältesten wartenden beziehungsweise laufenden Auftrags, ohne Inhalte oder
Kennungen. `null` bedeutet, dass kein passender Zeitstempel vorhanden ist;
die Zahl der passenden Aufträge bleibt gesondert unter `jobs` sichtbar. Bei
einem zukünftigen Zeitstempel durch Uhrabweichung wird das Alter auf null
begrenzt. Diese Beobachtung verändert keine Warnschwellen und ist für sich
allein kein Nachweis einer Anbieter- oder Nutzerkapazität.

Optionale technische Alarmmails gehen über das bereits autorisierte SMTP an `OPERATIONS_ALERT_EMAIL`. Der Freigabe-Recorder verwendet dafür das eigene vorhandene Operatorpostfach, wenn noch kein Empfänger gesetzt ist. Keine Kindernamen, Themen oder Antworten in Alarmen. Meldungen werden gebündelt, bei derselben Störung höchstens alle sechs Stunden; ein SMTP-Fehler bleibt als Fehler sichtbar. `scripts/monitor_mail_smoke.py` sendet genau einen ausdrücklich als TEST gekennzeichneten Alarm an dasselbe autorisierte Gmail-Postfach und prüft ausschließlich dessen eindeutige Testnachricht per Read-only-IMAP.

Zusätzliche Datenfristen: einzelne Verbrauchsmetadaten 90 Tage, administrative Auditereignisse 180 Tage, Monatskontingente aktueller plus zwölf vorherige Monate. Das sind keine Rechnungen. Für einen späteren Zahlungsbetrieb sind Rechnungsaufbewahrung, Tarifpreise und Zahlungsanbieter gesondert einzurichten.

Vor einem Rückweg auf den Stand vor Migration 0005 echte Verarbeitung pausieren: alter Code kennt weder den getrennten technischen Routingblocker noch das neue Löschjournal. Zusatzspalten können bei einem kompatiblen Code-Rollback stehen bleiben; die neuen Watchdog-/Restore-Timer werden beim Aktivieren eines alten Releases angehalten. Kein Schema-Downgrade mit Datenverlust als gewöhnlichen Rückweg verwenden.

Migration 0010 ergänzt ausschließlich Google-Identitäten und kurzlebige Anmeldevorgänge. Ein kompatibler Rückweg auf den bisherigen Release 1.0.0+14 ist mit `--rollback-compatible` ohne Schema-Downgrade möglich: bestehende Elternpasswörter und Familienschemata bleiben erhalten. Die optionale Google-Anmeldung entfällt dann vorübergehend; neue Google-Eltern haben ebenfalls ein eigenes Elternpasswort. Die zusätzlichen Tabellen erhalten, nicht per Downgrade löschen. Den HTML-Inhabernachweis für die SCHULPILOT-Subdomain bei längerem Rollback weiter bereitstellen oder den Rückweg um diese öffentliche Datei ergänzen. Keine anderen Domains oder Dienste ändern.

## Protokollkorrekturen1.8.0+41 · Schema0020/0021

0020 ergänzt ausschließlich die auditierte AttemptAssessment-Historie.0021
speichert bestätigte Aufgabenentscheidungen am Material, Bestätigungsdigest,
Auftragsursprung/Quellenrevisionen/Status, einen eindeutigen Quellschlüssel und
private Nachrichtenkontexte. Bestehende Antworten/Materialien werden nicht
umgeschrieben oder gelöscht. Alte erfasste Aufträge werden nicht als
Testbereinigung echter Familien entfernt. Eine unveränderte Bestätigung ist
idempotent; Kinder können bestätigte Quellen dadurch weiterhin nicht ändern.

Die normale Migration bleibt `python -m schulpilot.migrate` mit der geschützten
Serverumgebung; `scripts/deploy.sh` führt sie nach zwei überprüften Sicherungen
und dem Anhalten der eigenen API/Worker aus. Keine eigene SQL-Manipulation
privater Lernstände zur Abnahme. Neues Schema beim Code-Rückweg erhalten;
keinesfalls `alembic downgrade` oder ein Backup über neuere Antworten legen.
Vor Aktivierung den tatsächlichen vorherigen Releasezeiger notieren. Normaler
Rückweg nach einem kompatiblen Codeproblem:

```bash
ssh dorfspy 'python3 /opt/schulpilot/current/deploy/activate.py <vorheriger-release> --rollback-compatible'
```

Danach HTTPS/API, Login und die Datenansichten prüfen. Audit-/Aufgabenentscheidungen
sind nur mit dem neuen Code sichtbar. Einen nicht kompatiblen Rückweg zuerst in
einer isolierten Wiederherstellungsdatenbank prüfen. Quelle/Auftrag geändert ist
ein eigener Zustand und keine automatische fachliche Wissenslücke.

Reproduzierbare QA: beide ursprünglichen HTML-Dateien ausschließlich lesen;
Tests in `backend/tests/test_report_regressions.py`, `app/test/test_report_review_test.dart`
und `word_bank_regression_test.dart`. `qa/prepare_report_review.py` erstellt eine
normale, verifizierte eigene künstliche Familie mit geschütztem Checkpoint.
`qa/report_review.mjs` und `qa/android_report_review.py` verwenden ausschließlich
diese Familie. API-/Native-Logins nie in Argumenten ausgeben, keine fremden Konten
für Tests benutzen. Fehlgeschlagene echte Provideraufträge halten den Checkpoint;
kein automatischer Ersatzversuch. Abnahme/Blocker/69 Fälle stehen in
`docs/TEST_REPORT_REVIEW.md` und im aktuellen Handoff.


## Abnahme der Protokollkorrekturen1.8.0+41

Produktcode863d4f9, Release20261019T065608Z-863d4f9, Schema0021.
Kompatibler Rückweg auf20261019T063153Z-8990410 ohne Schema-Downgrade oder
Datenrücksicherung. Vor beiden Aktivierungen reguläre Sicherung success/Exit0,
sieben Dienste aktiv. Appquellen/Artefakte nach dem reinen Backendfix unverändert.
Zusätzliche reale Elternansicht nach nativen Antworten mit
`node qa/report_review_parent_result.mjs`; anschließend ausschließlich denselben
eigenen QA-Haushalt mit `.venv/bin/python qa/report_review_cleanup.py` exportieren
und regulär löschen. Das Skript verweigert fremde/fehlende Checkpoints und
ungeprüfte Fixturezahlen. Keine Zugangsdaten oder Exporte in der Übergabe.
125 betroffene Backendtests nach dem letzten Fix grün; vollständiger932er-Lauf,
346 Fluttertests, Builds und tatsächliche Web-/native Abnahme im Handoff.
GitHub-CI-Abrechnungssperre und97% Laufwerksbelegung sind dokumentiert.

## Fachtest19.10.2026 · lokale Schemaänderung0022

`0022_subject_content_blocks` ergänzt `materials.source_blocks` und ein
begrenztes `jobs.error_code`; vorhandene Quelltexte, Einheiten und Antworten
werden nicht umgeschrieben. Die Migration und der Bestandserhalt wurden in einem
isolierten PostgreSQL16-Schema getestet. Sie ist noch nicht in Produktion
angewendet. Eine spätere Aktivierung muss den üblichen `scripts/deploy.sh`-Pfad
mit vorab geprüften Sicherungen, angehaltenen SCHULPILOT-Diensten und dokumentiertem
kompatiblem Rückweg verwenden. Keine direkte SQL-Ausführung auf Familiendaten.

Die lokalen Fachfixtures sind künstlich und ersetzen keinen externen Providerlauf,
öffentlichen Browserlauf oder Android-Gerätetest. Der zugehörige Befundstatus und
die Grenzen stehen in `docs/FACHTEST_2026_10_19.md`.

## Interaktiver Ausbau1.26.0+97 ·23.10.2026

Release `20261023T092606Z-11ab8d4`, Produktcode `11ab8d4e75d075ce3dabc111b9646f19b736c5e8`,
Schema0031, fünf Dienste aktiv. Konfigurationsbackup:
`/var/backups/schulpilot/interactive97-config-20261023T072723Z`; alle17Dateien und Google-Nachweis
bytegleich erhalten, verschlüsselte Datenbank-/Upload-Sicherungen erfolgreich.
Direct-APK, Play-AAB, Web und exaktes Reparaturarchiv geprüft; öffentliche APK
und JavaScript stimmen bytegenau überein.

Neues persistiertes kind=scene kann von96 nicht vollständig gelesen werden.
Vor jedem Rückweg eigene Jobs abarbeiten lassen und aggregiert neueScene-JSONs
in learning_units.questions, unit_coaching.report und jobs.result prüfen.
Nach bereits gespeicherten Szenen kompatiblen97-Leser oder Vorwärts-Hotfix
verwenden; Schema nicht zurückstufen und keine alten Daten über neue Antworten
rücksichern. Die Nachprüfung zeigte dreimal0, nur als datierte Momentaufnahme.
Vorheriger Release `20261023T061617Z-a02314d` erhalten.
Vollständige Belege: [RELEASE_97_2026_10_23.md](RELEASE_97_2026_10_23.md).

## Neue JSON-Aufgabenformate ab Version99

`grouped` und `text_probe` erweitern persistierte JSONs ohne SQL-Migration;
Schema0031 allein beweist deshalb keine Rückwegkompatibilität. Nach einem
möglichen Start der neuen API/Worker stoppt die Aktivierung bei einem späten
Fehler beide Dienste und erhält den neuen Releasezeiger. Sie startet den alten
Code nicht automatisch wieder, auch nicht mit `--rollback-compatible`.
Kompatiblen99-Leser reparieren beziehungsweise einen Vorwärtsfix deployen.
Fehler vor dem möglichen neuen Writerstart behalten den bisherigen Rückweg
nur bei unverändertem Schema.

Vor jeder gesonderten Rückwegentscheidung `learning_units.questions`,
`unit_coaching.report`, `jobs.result` und `jobs.payload` auf neue Verträge prüfen;
auch gespeicherte Coaching-Beobachtungen können gruppierte Aufgabentypen
referenzieren. Einzelne aggregierte Abfragen im laufenden Betrieb sind nur
datierte Beobachtungen, keine gemeinsame schreibgesperrte Momentaufnahme.
Vorhandene neue Antworten erhalten, keine alte Gesamtdatenbank darüberlegen.
Details und tatsächliche Veröffentlichung: [Release99](RELEASE_99_2026_10_23.md).

#### Einordnung des Wiederherstellungsberichts und Warnung bei unbekannter Journalvollständigkeit

Ein erfolgreich entschlüsseltes und in eine isolierte Datenbank eingespieltes
Backup belegt ausschließlich die technische Wiederherstellungsprobe und die
Signaturen der tatsächlich verwendeten Journalzeilen. Auch die Prüfung auf eine
aktuell leere Outbox beweist nicht, dass ältere Löschbelege im Journal vorhanden
sind. Ein künstlicher Gegenversuch hat gezeigt, dass ein authentisches, aber
veraltetes Journal eine nach der Sicherung gelöschte Familie nicht entfernt.

Der aktuelle Prüfdienst schreibt daher `erasure_journal_completeness_verified:
false` und `activation_authorized: false`. Der Monitor meldet für einen ansonsten
gültigen, frischen Bericht `restore_journal_completeness_unverified` — auch für
ältere Berichte und auch dann, wenn ein Bericht allein einen anderen Wahrheitswert
behauptet. Der bestehende Fünf-Minuten-Monitor prüft diesen Zustand bei jedem
Lauf. Ist der Operator-Empfänger konfiguriert, versendet er bei neuer oder
veränderter Störung eine neutrale Mail und bei unveränderter Störung frühestens
nach sechs Stunden erneut; SMTP-Fehler werden beim nächsten Lauf erneut versucht.
Solange die Warnung besteht, beendet sich der Monitoring-Einmallauf mit Exit 1
und erscheint in systemd als fehlgeschlagen. Der separate Fünf-Minuten-Timer
bleibt davon unberührt. Der Alarm ist eine Betriebsmeldung, keine technische
Sperre einer separat gestarteten Wiederherstellung.
Der Alarm bleibt bis zu einem tatsächlich implementierten Vollständigkeitsnachweis
bestehen. Die technische Wiederherstellungsprobe und ihr Alarm sind kein
Freigabeweg für Nutzerdaten. Eine produktive Wiederherstellung benötigt zuerst
einen unabhängig belegten vollständigen aktuellen Journalstand und den
koordinierten Writer- und Zwei-Host-Fence. Ohne diese Nachweise darf die getrennte
Datenbank nicht freigegeben werden. `scripts/reconcile_restore.py` gibt diese
Einschränkung ebenfalls ausdrücklich aus.

Die normale Aufbewahrungsprüfung verwendet weiterhin die technische Prüfung des
Berichts; dieser neue Warnhinweis stoppt die Rotation nicht automatisch. Damit
wird ein stilles Überschreiten der 14-Tage-Grenze oder ein unkontrollierter
Speicheranstieg durch einen permanenten Rotationsstopp vermieden. Die Rotation
ist kein Beleg für eine sichere Aktivierung. Diese Änderung ist lokal geprüft;
der produktive Wächter und echte Warnzustellung sind erst nach Auslieferung und
eigener Überprüfung belegt.

Der manuelle Abgleich mit `scripts/reconcile_restore.py` lehnt Aufrufe ohne
`--diagnostic-only` grundsätzlich ab, bevor Datenbank oder Uploadkopie geöffnet
oder verändert werden. Es existiert bisher kein akzeptierter Beleg für eine
vollständige Journalkette unter durchgehendem Writer-Fence. Der ausdrückliche
Diagnosemodus ist ausschließlich für eine isolierte Kopie bestimmt und
bescheinigt keinerlei Vollständigkeit oder Freigabe; er dient dazu, Tests und
Schadensanalyse auszuführen, während der eigentliche Freigabeweg gesperrt ist.
Diese CLI-Änderung verhindert weder die manuelle oder anderweitige Aktivierung
einer solchen Datenbank noch die Verwendung alter Toolversionen. Ein technischer
Produktions-Cutover benötigt zusätzlich einen unabhängig durchgesetzten Fence
und eine revisionsgebundene Prüfung; ein Schalter ist kein Ersatz dafür.
