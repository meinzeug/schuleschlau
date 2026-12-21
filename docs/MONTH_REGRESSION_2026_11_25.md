# Reproduzierbare 30-Schultage-Regression

Der neue Lauf verwendet ausschließlich eine automatisch isolierte Testfamilie,
lokal erzeugte künstliche Fotos und fest programmierte Providerantworten. Er
setzt weder die Systemzeit noch Produktionsdaten. Die beiden Testquellen sind
die vorhandenen künstlichen Szenen zu Geographie und Geschichte; sie sind
keine Abdeckung eines vollständigen Lehrplans.

Für 30 getrennte Wochentage wird je ein eigenes Foto über die API hochgeladen,
die zweistufige Erkennung und eine ausdrücklich gestartete Paketvorbereitung
werden über den regulären Worker verarbeitet und eine gespeicherte Runde wird
beantwortet. Jede zweite Runde nutzt einen Hinweis; jede fünfte enthält eine
bewusst unbekannte Antwort, die unklar bleiben muss. Ein doppelter Upload wird
mit demselben Schlüssel wiederholt. Zwei getrennt angemeldete Gerätesitzungen
lesen den gespeicherten Stand. Der separate Rückblickauftrag wird regulär
abgeschlossen. Für einen Rückblick sind die simulierten Kosten unbekannt;
alle anderen Testpreise sind künstlich gemeldete Werte, keine Echtgeldbeträge.

Der Test stellt die Tages-, Sitzungs-, Auftrags- und gespeicherten
Antwortzeitpunkte sowie die Ratenfenster innerhalb des Testprozesses um; zwei
Anmeldungen werden an jedem Testtag erneuert. Ein Lernpausentag und ein
ausgelassener Tag erzeugen bei der lesenden Abfrage keinen neuen Auftrag. Die
globale Provider-Monatszuordnung verwendet noch die Systemuhr des Testhosts;
der Lauf belegt daher keinen vollständigen Monatswechsel aller Kostenbudgets.
Auch tatsächliche Lernzeit, langfristige Lernwirkung und echte OCR werden
nicht simuliert oder als bestanden ausgegeben.

Zusätzlich laufen bestehende künstliche Fälle für Fehler und bewusste
Wiederholung, eine geänderte Quelle, Unterbrechung, Mitternacht, Nachholen,
freiwilliges Lernen an einem freien Tag und Entwürfe auf zwei Geräten. Diese
Fälle sind separate Regressionen; sie wurden nicht als 30-mal tatsächlich
erlebte Netzwerk- oder Gerätetests ausgegeben.

Der Runner startet nur die explizit genannten Tests mit bereinigter Umgebung,
isolierter Datenbank und ohne übernommene Anbieterzugänge. Der Monatsfall
sperrt Python-Netzwerkverbindungen zusätzlich während des künstlichen Laufs.
Ein JUnit-Abgleich lehnt ausgelassene, doppelte oder fehlgeschlagene Fälle ab.
Der Tagesbericht enthält nur künstliche Kennungen, Quellenrevisionen,
Planumfang, Auftragsstatus und Kostenarten sowie Ergebnis-/Hilfestatus. Seine
30 Tage, 120 unterschiedlichen Aufträge, beide Fächer, ein unbekannter Betrag
und der Fingerabdruck der Testdatei werden geprüft. Das Prüftor kann so
wiederholt werden:

```sh
python qa/run_month_regression.py --database postgresql
python qa/run_month_regression.py --database sqlite
python -m pytest -q qa/test_run_month_regression.py
```

Die Runner geben den Pfad zum erzeugten synthetischen JSON-Bericht und zum
JUnit-Ergebnis in einem neuen temporären Verzeichnis aus. PostgreSQL benötigt
lokale PostgreSQL-Werkzeuge; eine separate Testinstanz wird gestartet und
wieder entfernt. Es gibt keine Provideraufrufe oder echten Kinderkonten.

**Ausführung am 25.11.2026:** Das PostgreSQL- und das SQLite-Prüftor bestanden
jeweils alle elf ausgeführten Fälle. Der [synthetische Tagesbericht](evidence/month-regression-2026-11-25-postgresql.json)
enthält 30 Tage, 30 Quellen und Runden, 60 gespeicherte Antworten und 120
Aufträge. Die beiden Fächer sind je 15-mal vertreten; ein Auftrag behält
unbekannte Kosten. Der Bericht nennt den SHA-256-Fingerabdruck der
Testdatei. Neun separate Prüfungen des Auswertungswerkzeugs bestanden; sie
prüfen unter anderem, dass keine der beiden Mitternachtsvarianten fehlt.
Ein lokaler JavaScript-Webbuild für die anschließende Browserprüfung war
erfolgreich. Der gesonderte Wasm-Trockenlauf meldete Inkompatibilitäten in
`flutter_tts`; er gilt nicht als bestandener Wasm-Build.

Die Anwendung für den Test stammt vom Ausgangsstand `bd24e9a`, ohne Änderungen
an Anwendungscode oder Laufzeitkonfiguration. Der Webbuild verwendete Flutter
3.47.7/Dart 3.13.5; die lokale Browserautomatisierung verwendete Chrome
156.0.8078.47, Node 22.23.1 und Python 3.12.3. Das Prüfszenario und seine
Konfiguration liegen versioniert im Repository; der Tagesbericht enthält
zusätzlich den Fingerabdruck der ausführenden Backend-Testdatei.

## Wiederholung am 20.12.2026

Auf `ba03fe54` bestanden die elf oben genannten Fälle jeweils mit
isoliertem SQLite und PostgreSQL 16.16. Die neun Prüfungen des
Auswertungswerkzeugs bestanden ebenfalls. Beide Berichte enthielten
je 30 verschiedene Schultage, Seiten und Einheiten sowie 60 Antworten
und 120 unterschiedliche abgeschlossene Aufträge. Pro Lauf blieb genau
eine Kostenangabe unbekannt. Alle Anbieterantworten waren simuliert.
Die temporären Berichte wurden nach dem Abgleich entfernt.

## 30 Fototage in Flutter Web am 21.12.2026

Zwei isolierte Durchläufe mit dem Produktstand `a5667e9b` erreichten
den 30. Schultag. Der zweite Durchlauf prüfte zusätzlich die einzelnen
Quellenrevisionen, Aufgabenzuordnungen und Rückmeldungsmarker. Datum,
Fach, Hilfe bei der ersten Aufgabe, Ergebnis der zweiten Aufgabe und
alle 120 simulierten Kostenangaben stimmten zwischen den Läufen überein.

Die künstliche Familie speicherte in Chrome einmal die Elternvorgaben
für alle Wochentage mit fünf Minuten täglich, 35 Minuten wöchentlich
und fünf Minuten pro Runde. Erinnerungen und Push waren ausgeschaltet.
Anschließend meldete sich ausschließlich das Kind an. Je Tag verwendete
es zwei getrennte Chrome-Prozesse mit Touch bei 390 × 900 Pixeln.

1. Auf der Startseite die heutigen Heftseiten öffnen, über die Dateiauswahl
   ein künstliches Foto laden, den Zuschnitt übernehmen und die Fotos abgeben.
   Danach endet der erste Browserprozess.
2. Der Test ruft die regulären Worker-Schritte einzeln auf. Zwei simulierte
   Lesungen bestätigen die Seite. Ein Paketauftrag bereitet genau einen
   Teil mit zwei Aufgaben vor. Die gespeicherte Runde hat noch keine
   Antwort und keine Lernzeit.
3. Das Kind meldet sich neu an, öffnet den abgegebenen Schultag und startet
   die vorbereitete Runde. Nach jeder Antwort lädt es die Ansicht neu.
   Die Rückmeldung muss zum selben Versuch gehören. Erst ein Tipp auf
   „Weiter“ oder „Ergebnis ansehen“ bestätigt sie.
4. Ein separater, simulierter Rückblick schließt den Ablauf ab. In diesem
   Test entstehen 30 zusätzliche, ungestartete Anschlussübungen. Jede
   gehört genau einer abgeschlossenen Runde. Sie erzeugen keine weiteren
   Antwortversuche oder Aufträge.

Pro Durchlauf blieben 30 verschiedene Schultage, 30 unterschiedliche
Fotos mit bestätigter Revision 2, 30 abgeschlossene Tagesrunden und
60 Antworten erhalten. Alle 60 Rückmeldungen wurden bestätigt.
15 erste Antworten hatten einen ausdrücklich angeforderten Hinweis.
Die zweite Aufgabe folgte jeweils auf das Öffnen der Erklärung und
zählt hier als unterstützt. Sechs freie Antworten blieben unklar.
Der erste Lauf enthielt 15 selbstständig richtige und 39 unterstützt
richtige Antworten. Es gab keine Push-Zustellung und keinen externen
Anbieteraufruf.

### Tagesbelege des zweiten Durchlaufs

Jede Nummer bezeichnet die im Test erzeugte Seite. Die beiden Lesungen
meldeten jeweils 17 künstliche Kosteneinheiten, das Paket 23. Beim
Rückblick blieben gemeldete Null und fehlender Betrag getrennt.
Das sind ausschließlich Testwerte. Der 11. und 21. September sowie die
Wochenenden waren ausgelassen. Dafür entstanden keine Tagesrunden.

| Seite | Datum 2026 | Fach | Hinweis bei Aufgabe 1 | Aufgabe 2 | Rückblick |
| ---: | --- | --- | --- | --- | --- |
| 1 | 01.09. | Geographie | nein | richtig | 0 |
| 2 | 02.09. | Geschichte | ja | richtig | 0 |
| 3 | 03.09. | Geographie | nein | richtig | 0 |
| 4 | 04.09. | Geschichte | ja | richtig | 0 |
| 5 | 07.09. | Geographie | nein | unklar | 0 |
| 6 | 08.09. | Geschichte | ja | richtig | 0 |
| 7 | 09.09. | Geographie | nein | richtig | unbekannt |
| 8 | 10.09. | Geschichte | ja | richtig | 0 |
| 9 | 14.09. | Geographie | nein | richtig | 0 |
| 10 | 15.09. | Geschichte | ja | unklar | 0 |
| 11 | 16.09. | Geographie | nein | richtig | 0 |
| 12 | 17.09. | Geschichte | ja | richtig | 0 |
| 13 | 18.09. | Geographie | nein | richtig | 0 |
| 14 | 22.09. | Geschichte | ja | richtig | 0 |
| 15 | 23.09. | Geographie | nein | unklar | 0 |
| 16 | 24.09. | Geschichte | ja | richtig | 0 |
| 17 | 25.09. | Geographie | nein | richtig | 0 |
| 18 | 28.09. | Geschichte | ja | richtig | 0 |
| 19 | 29.09. | Geographie | nein | richtig | 0 |
| 20 | 30.09. | Geschichte | ja | unklar | 0 |
| 21 | 01.10. | Geographie | nein | richtig | 0 |
| 22 | 02.10. | Geschichte | ja | richtig | 0 |
| 23 | 05.10. | Geographie | nein | richtig | 0 |
| 24 | 06.10. | Geschichte | ja | richtig | 0 |
| 25 | 07.10. | Geographie | nein | unklar | 0 |
| 26 | 08.10. | Geschichte | ja | richtig | 0 |
| 27 | 09.10. | Geographie | nein | richtig | 0 |
| 28 | 12.10. | Geschichte | ja | richtig | 0 |
| 29 | 13.10. | Geographie | nein | richtig | 0 |
| 30 | 14.10. | Geschichte | ja | unklar | 0 |

### Wiederholung und Grenzen

Mit aktivierter Backend-Testumgebung, den gesperrten Abhängigkeiten
in `qa/`, lokalem Chrome und dem JavaScript-Webbuild aus dem Projektstamm
ausführen. Der lange Browsermonat läuft auf ausdrücklichen Aufruf.
Das Werkzeug prüft JUnit und die 30 Tagesbelege. Es gibt nur synthetische
Ergebnisse und den Fingerabdruck des Webbuilds aus und entfernt sein
temporäres Verzeichnis.

```sh
python -m pytest -q qa/test_run_photo_browser_month.py
python -u qa/run_photo_browser_month.py --web-dir app/build/web
```

Der Browser sprach ausschließlich mit dem lokalen Testserver. Die
Testdatenbank war jeweils ein neues SQLite. Der Test hält den
simulierten Schultag fest und erhält für gespeicherte Antworten die
Reihenfolge der Eingaben. Die Anbieterperiode folgt weiterhin der
Hostuhr. Der Test misst keine Lernzeit, echte OCR, fachliche Wirksamkeit,
Zustellung auf Geräten oder echte Gebühren. Eine eigene Prüfung des
regulären Worker-Dienstes steht im [Plan zu automatischen Runden](AUTO_ROUND_PLAN_2026_11_28.md).

Die getrennten API-Prüfungen bestanden auf SQLite und PostgreSQL 16
mit jeweils elf Fällen. Neun Tests des API-Auswertungswerkzeugs
und zehn des Browser-Auswertungswerkzeugs bestanden ebenfalls.

## Früherer Browserversuch und offene Abnahme mit realem Anbieter

Der frühere mobile Browserlauf mit künstlichen Anbieterantworten wurde
nach 28 Tagen auf Nutzerwunsch angehalten. Vorherige Versuche scheiterten
an instabilen Fokus- und Tabwechseln im Testtreiber. Der neue Auftrag
vom 20.12.2026 beschränkt diese Tests auf künstliche Materialien und
geeignete Testkonten. Der Monat mit regulär reservierten echten
Anbieteraufrufen bleibt offen. Ebenso offen sind die breite fachliche
Abdeckung, die Einbeziehung von Elternnoten und die langfristige
Lernstandsentwicklung.
