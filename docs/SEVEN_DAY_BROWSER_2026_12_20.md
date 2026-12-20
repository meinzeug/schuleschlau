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
