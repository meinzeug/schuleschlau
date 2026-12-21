# Sieben Lerntage nach einer Elterneinstellung

Am 20.12.2026 hat Codex den Kinderweg aus [Issue #1](https://github.com/meinzeug/schuleschlau/issues/1)
in Chrome 159.0.8154.112 mit dem lokalen JavaScript-Releasebuild von Flutter
3.47.7 geprüft. Ausgangspunkt war `11b4bf3d`. Die Anwendung blieb unverändert.

## Was die Oberfläche gezeigt hat

Die lokale Testdatenbank enthält eine künstliche Familie mit bestätigtem
Elternkonto und eigenem Kinderprofil. Die Eltern melden sich einmal im
Browser an, wählen alle sieben Wochentage und speichern fünf Minuten pro
Tag, 35 Minuten pro Woche und fünf Minuten je Runde. Erinnerungen und
Push sind aus. Der Test prüft die gespeicherten Werte und genau eine
neue Einstellungsrevision. Die Kontoanlage selbst erfolgt im API-Testaufbau.

Das Kind beginnt jeden Tag in einem neuen Browser. Es wählt „Heute keine
neuen Seiten“, öffnet den leeren Fotoeinstieg und lädt ihn neu. Der
Schultag behält seine Kennung. Auf der Startseite beginnt das Kind die
einzige für heute vorgeschlagene Runde mit höchstens fünf geplanten Minuten.

Nach der ersten Antwort schließt der Test den Browserkontext. In einem
frischen Kontext mit der anderen Bildschirmbreite meldet sich das Kind
erneut an und wählt „Rückmeldung ansehen“. Nach der zweiten Antwort wird
die Runde neu geladen. Beide Male müssen dieselben gespeicherten Versuche
und die noch ungelesene Rückmeldung vorliegen. Erst „Weiter“ beziehungsweise
„Ergebnis ansehen“ quittiert sie. Der Rückblick wird sichtbar.

| Prüfung | Lokaler Durchlauf |
| --- | --- |
| Touchansicht und Desktop | 390 × 900 und 1280 × 900 Pixel an jedem Tag, Startansicht täglich gewechselt |
| Neue Kindersitzungen | 14, keine weitere Elternanmeldung |
| Check-ins und gespeicherte Schultage | Je 7 an 7 aufeinanderfolgenden simulierten Daten |
| Gestartete und abgeschlossene Runden | 7 verschiedene, jeweils genau ein Start |
| Antworten | 14 verschiedene Versuche, je eine Antwort pro Aufgabe |
| Externe Anbieteraufrufe, Jobs, Verbrauchseinträge und Push-Aufträge | Je 0, keine externen Kosten |

Die sieben künstlichen Ausgangsrunden stammen aus derselben Vorlage wie
im [API-Test](../backend/tests/test_seven_day_onboarding.py). Der normale
Demo-Rückblick darf eine feste Anschlussübung je Abschluss bereitstellen.
Auch diese kann der Planer an einem Folgetag wählen. Beim ersten vollständigen
Durchlauf wurden vier Ausgangsrunden und drei solcher Anschlussübungen
abgeschlossen. Die Auswahl ist nicht vorgegeben. Mehrfache Anschlussübungen
zum selben Abschluss, ersetzte Runden oder wiederholte Antworten lassen
die Prüfung scheitern.

## Wiederholen

Mit den gepinnten Abhängigkeiten aus `backend/requirements-dev.lock`, dem
Flutter-SDK aus [toolchain.json](../toolchain.json), Node und lokalem
Google Chrome im Projektverzeichnis ausführen.

```bash
(cd app && flutter pub get --enforce-lockfile && flutter build web --release --no-pub --no-web-resources-cdn --csp)
(cd qa && npm ci --ignore-scripts --no-audit --no-fund)
python -m pytest -q backend/tests/test_seven_day_onboarding.py backend/tests/test_daily_planner.py
python -m unittest discover -s qa -p test_run_notebook_local_browser.py
python qa/run_notebook_local_browser.py --web-dir app/build/web
```

Der [Browserlauf](../qa/run_notebook_local_browser.py) verlangt den
[Sieben-Tage-Fall](../backend/tests/test_seven_day_browser.py) genau
einmal und erfolgreich im JUnit-Ergebnis. Die [Chrome-Steuerung](../qa/seven_day_browser.mjs)
bedient Flutter und beobachtet dessen Anfragen. Sie setzt keine
Antworten über eigene API-Aufrufe. Die SQLite-Datenbank, Sitzungen und
Zufallspasswörter gehören ausschließlich zum isolierten Test.

Die Testuhr verschiebt den Serverkalender und die Uhr der Ratenbegrenzung.
Ein erster Versuch mit identischen Zeitstempeln für beide Antworten konnte
die jüngste Rückmeldung nicht zuverlässig bestimmen. Die Testuhr erhält
jetzt den zeitlichen Abstand der Eingaben. Produktivlogik und Limits sind
unverändert. Gemessene Lernminuten, die Qualität einer Erkennung oder
KI-Ausgabe, fachliche Festigung, Push-Zustellung, Android und ein Monat
mit Schulfotos benötigen jeweils eigene Nachweise.

## Ergänzende Prüfungen zu Issue #1

Auf `bad81a94` bestanden lokal alle 45 Fälle des Chrome-Laufs. Auf einem
frischen PostgreSQL-16-Testcluster bestanden 209 Fälle einschließlich
Tagesplanung, Hausaufgaben aus belegten Quellen, Sitzungswiderruf bei
Export und Löschung, Eltern-Erinnerungen und Tutor. Der auf PostgreSQL
übersprungene Fall zur SQLite-Schreibsperre bestand separat auf SQLite.

```bash
python scripts/test_postgres.py backend/tests/test_{seven_day_onboarding,daily_planner,homework_source_guard,unconfirmed_deletion,export_membership_serialization,deletion_session_lock,unit_deletion,parent_goal_reminders,tutor,public_privacy}.py
python -m pytest -q backend/tests/test_deletion_session_lock.py::test_sqlite_child_writer_serializes_session_revocation
```

Die aktuelle [Seitenprüfung](../AGENTS.md) lässt unsichere Stellen bei
der automatischen Prüfung aus. Kinder können ein neues Foto anbieten.
Eine manuelle Textkorrektur bleibt den Eltern vorbehalten. Zeitvorgaben
sind Mindestziele. Ein abgeschlossener Lerntag belegt für sich keine
fachliche Festigung. Die [separate Abrufprüfung](ROADMAP_RECALL_2026_11_06.md)
behandelt die drei selbstständigen Prüftage über mindestens sieben Tage.

### Einzelne Heftseite neben einer offenen Rückmeldung

In einer zusätzlichen lokalen Probe am 21.12.2026 ergänzte eine temporäre
Kopie des [Siebentagetests](../backend/tests/test_seven_day_browser.py)
die sieben künstlichen Seiten um eine weitere unbestätigte Seite ohne
Schultag. Der [Browserablauf](../qa/seven_day_browser.mjs) lief mit dem
Webbuild von `2091d8a2` bei 390 und 1280 Pixeln.

An jedem der sieben Tage öffnete „Heftseite ansehen“ vor dem Check-in
und nach erneuter Anmeldung dieselbe Seite. „Heutige Seiten scannen“
war vor dem Check-in sichtbar. Nach „Heute keine neuen Seiten“ öffnete
„Heutige Heftseiten“ den Fotoassistenten. Der erste Aufruf legte den
Schultag an. Das erneute Öffnen neben der Rückmeldung zeigte den
Einstieg „Erste Seite fotografieren“ für denselben Tag.

Nach der Rückkehr zeigte „Rückmeldung ansehen“ den ursprünglichen
Versuch. Die API verzeichnete sieben verschiedene Tagespläne und
14 eindeutige Antworten. Die einzelne Seite behielt ihren Status und
ihre Revision. Es gab keine Anbieteraufträge und keine Verbrauchsbelege.
Die zusätzlichen Seitenaufrufe gehören zur lokalen Probe. Die festen
[Navigationstests](../app/test/child_routine_entry_test.dart) verwenden
Platzhalter für die Zielseiten.

## Getrennter Android-Versuch am 20.12.2026

Der Lauf verwendete den [lokalen Debug-Einstieg](../app/qa/fraction_device_main.dart)
und das getrennte Paket `de.dorfspy.schulpilot.updateprobe` aus demselben
Anwendungscode wie `bad81a94`, Version 1.38.195+350. Der Test lief in einem
frischen, beschleunigten Pixel-6-Emulator mit Android 15 (API 35, x86_64,
Google APIs, 1080 × 2400 Pixel bei 420 dpi), Google-Play-Diensten 24.23.35
und Gboard 14.2.09. Das lokal vorhandene Emulatorprogramm 37.2.13.0 und
das Systemabbild in Revision 9 weichen von [den Projektversionen](../toolchain.json)
37.2.12 und 7 ab. Ein physisches Gerät und der signierte Releasebuild
bleiben separat zu prüfen.

Für den Geräteversuch wurde die [lokale HTTPS-Verbindung](PACKAGE_FRACTION_ANDROID_ACCEPTANCE.md)
mit eigenem kurzlebigen Zertifikat und ADB-Portweiterleitung verwendet.
Ein temporärer Testaufbau hat die Testuhr und die sieben Ausgangsrunden
aus dem API-Test verwendet. Die künstliche Familie hatte eine eigene
SQLite-Datenbank. Einmalig speicherte das Elternkonto im Browser die
oben genannten Einstellungen. Anschließend erfolgten alle Lernaktionen
auf dem Emulator im Kinderkonto.

1. „Heute keine neuen Seiten“ wählen, den Fotoeinstieg öffnen und ohne
   Upload zu „Heute“ zurückkehren. Die vorgeschlagene Runde starten.
2. Die erste Antwort über die Oberfläche eingeben. Nach der sichtbaren
   Rückmeldung den App-Prozess beenden und neu starten. „Rückmeldung
   ansehen“ muss zum gespeicherten Versuch führen. Erst dann weitergehen.
3. Die zweite Aufgabe bearbeiten. Ziffern mit der eingeblendeten Tastatur
   eingeben. Nach einem weiteren Kaltstart die Rückmeldung erneut öffnen,
   zum Ergebnis gehen und den gespeicherten Stand prüfen.
4. Erst nach dem Abgleich die Testuhr um einen Tag weiterschalten. Die
   bestehende Kindersitzung bleibt über die Kaltstarts erhalten.

Beim ersten Versuch mit der Standardverbindungsdauer des lokalen
Testservers blieb der Check-in am zweiten Tag aus. Verbindungswarnungen
und erneutes Tippen waren bereits am ersten Tag aufgetreten. Dieser
Versuch wurde nach einem vollständigen Tag beendet. Für den zweiten Lauf
wurden die Testdaten neu angelegt. Der lokale Uvicorn-Testserver hielt
inaktive Verbindungen 180 Sekunden offen. Das ändert keine
Produktkonfiguration und belegt keine Fehlerursache. Ein getrennter
[Vergleich der Fächerabrufe](PACKAGE_FRACTION_ANDROID_ACCEPTANCE.md)
prüfte beide Einstellungen mit reinen Lesezugriffen.

Im zweiten Lauf gelangen alle sieben Tage mit einer Kindersitzung. Nach
jeder der 14 Antworten wurde die App vollständig beendet und die richtige
Rückmeldung nach dem Kaltstart geöffnet. Für jeden Tag stimmten die
kumulierten Datenbankzahlen mit den angezeigten Ergebnissen überein.

| Gespeicherter Stand | Ergebnis |
| --- | --- |
| Verschiedene Schultage und Check-ins | je 7 |
| Gestartete und abgeschlossene Runden | je 7, davon vier Ausgangsrunden und drei lokale Anschlussübungen |
| Eindeutige Versuche und quittierte Rückmeldungen | je 14 |
| Weitere Elternanmeldungen, Anbieteraufrufe, Jobs, Verbrauchseinträge und Push-Aufträge | je 0 |

Die Gerätesteuerung lief lokal über ADB und die Android-Bedienoberfläche.
Die Testdatenbank lieferte die erwarteten Lösungen für die künstlichen
Aufgaben und diente zum Abgleich. Nur die App gab Antworten ab. Der
Geräteversuch ist ein separater manueller Abnahmenachweis mit temporärer
Steuerung. Im regulären CI-Lauf ist die Webreise verpflichtend.

## Zusätzlicher Android-Lauf über Caddy am 20./21.12.2026

Auf Stand `2a03ca59` lief dieselbe künstliche Woche in einer getrennten
Debug-App auf dem oben beschriebenen Android-15-Emulator. Die Eltern
speicherten die Vorgaben einmal im lokalen Flutter-Webbuild. Anschließend
verwendete ausschließlich die App den Kinderzugang. Zwischen der
ADB-Weiterleitung und Uvicorn mit fünf Sekunden Keep-Alive stand diesmal
Caddy 2.6.2 mit lokalem HTTPS und einem kurzlebigen Testzertifikat.

Der erste Testserver endete nach den Antworten des ersten Tages vorzeitig.
Für die vollständige Prüfung wurden die Daten der Test-App gelöscht und
eine neue künstliche Familie in einer eigenen SQLite-Datenbank angelegt.
Am zweiten simulierten Tag wartete die Steuerung nach Anzeige des
Check-ins zusätzlich neun Sekunden, bevor sie einmal tippte. Die
Tagesmeldung kam an. Am dritten Tag öffnete eine gespeicherte Anschlussübung
direkt die erste Frage. Die Steuerung wartete zunächst auf eine Einführung.
Nach Anpassung der Steuerung lief dieselbe Runde ohne zweiten Start weiter.

Die App zeigte die Rückmeldung nach jeder Antwort und nach jedem der
14 anschließenden Kaltstarts erneut. Ziffern wurden über die Android-Eingabe
bei eingeblendeter Tastatur eingetragen. Beim Wechsel zum nächsten Tag
prüfte der Test jeweils auch alle früheren Versuche und ihre IDs.

| Abschluss der separaten Prüfung | Anzahl |
| --- | ---: |
| Kinderanmeldungen | 1 |
| Check-ins, verschiedene Schultage und Rundenstarts | je 7 |
| Abgeschlossene Runden | 7 |
| Antwortanfragen, verschiedene Versuche und bestätigte Rückmeldungen | je 14 |
| Lokale Anschlussübungen mit jeweils eigener Ursprungsrunde | 7 |
| Zusätzliche Elternanmeldungen, externe Aufträge, Verbrauchseinträge und Push-Aufträge | je 0 |

Die Anschlussübungen zählen zur Vorbereitung. Ihre Anzahl beschreibt
keine zusätzlich abgeschlossenen Runden. Die lokale Steuerung, Testdaten,
Portweiterleitung, Test-App und das Testzertifikat wurden entfernt.
Die Beobachtung belegt den Ablauf mit diesem lokalen Proxy. Die Ursache
der Verbindungswarnung im direkten Aufbau bleibt offen. Der Lauf prüfte
weder ein physisches Gerät noch einen echten Anbieter oder den öffentlichen
Server.
