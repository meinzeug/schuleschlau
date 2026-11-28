# Isolierter Clarify-Test für Hausaufgaben

Der standardmäßig deaktivierte Test
`backend/tests/test_homework_clarify_real_ai_optin.py` verwendet ausschließlich
eine fest im bestehenden künstlichen Testmaterial definierte Rechteckaufgabe.
Eine frühere Rückfrage wird ausdrücklich als Testfixture angelegt; sie ist
kein Beleg für eine tatsächlich erzeugte erste KI-Antwort. Ein regulärer
`clarify`-POST erzeugt genau einen Tutorauftrag und eine Reservierung. Der
Test führt höchstens einen Workerschritt aus, wiederholt bei Fehlern nicht und
verwendet keinen Anbieterfallback. Er prüft die gespeicherte Rückfrage oder
quellengebundene Übersicht sowie, dass keine Lernversuche entstehen.

Für einen ausdrücklich freigegebenen echten Aufruf muss
`SCHOOLSCHLAU_ISOLATED_CLARIFY_REAL_AI=1` gesetzt sein. Die Variablen
`SCHOOLSCHLAU_ISOLATED_ROUTE` und optional `SCHOOLSCHLAU_ISOLATED_KEY` verweisen
auf getrennte, außerhalb des Repositories liegende reguläre Dateien mit Modus
`0600`. Die erste enthält eine ausdrücklich für den künstlichen Test geprüfte
OpenRouter-Konfiguration ohne Schlüssel, die zweite ausschließlich den
Zugangsschlüssel. Alternativ darf der serverlokale Prozess den vorhandenen
Schlüssel direkt aus seiner Umgebung verwenden: Dafür
`SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY=1` setzen und keinen Schlüsselpfad
angeben. Modell und einzelner Upstream müssen zusätzlich über
`SCHOOLSCHLAU_ISOLATED_EXPECTED_MODEL` und
`SCHOOLSCHLAU_ISOLATED_EXPECTED_UPSTREAM` mit der reservierten Route
übereinstimmen, bevor der Worker aufgerufen wird. Keine Schlüsselwerte in
Befehle, Git oder Ausgaben schreiben. Die
normalen Modell-, Anbieter-, Preis- und Datenschutzprüfungen bleiben aktiv.

`pytest -q -s backend/tests/test_homework_clarify_real_ai_optin.py::test_fixed_clarification_with_real_provider`
erstellt die isolierte SQLite-Testdatenbank über die bestehende Testfixture.
Sie erhält für diesen einen Test ein Limit von einem Aufruf und höchstens fünf
USD Gesamtreservierung. Die Ausgabe nennt Status, Modell, Kostenquelle und
gemeldete beziehungsweise unbekannte Kosten; sie enthält keine Modelltexte.
Nach der Prüfung sind die temporären Dateien und die Testdatenbank zu löschen.

Die isolierte Testdatenbank besitzt **eigene** Verbrauchszähler. Selbst bei
gleichen öffentlichen Routenmetadaten belegt sie weder die produktive Route
noch die atomare Durchsetzung produktiver Limits. Die synthetischen Tests für
Erfolg, Fehler und Testkonfiguration benutzen ausschließlich einen simulierten
Anbieter. Ohne tatsächlichen Opt-in-Aufruf ist kein Echtanbietertest belegt.

## Einzelner künstlicher Echtlauf am 28.11.2026

Mit dem Teststand `6ca91c07` wurde der Test auf dem Projektserver in einer
temporären, privaten SQLite-Umgebung einmal ausgeführt. Eine feste künstliche
Rechteckaufgabe und die vorher ausdrücklich als Fixture angelegte Rückfrage
dienten als Eingabe. Die Anfrage nutzte den normalen `clarify`-API-Einstieg,
eine lokale Reservierung und genau einen Workerdispatch. Die aktive
OpenRouter-Konfiguration wurde ohne Schlüsselwerte serverlokal als temporäre
Metadaten bereitgestellt und unmittelbar vor dem Aufruf mit dem aktuellen
Stand verglichen. Zusätzlich verglich der Test das reservierte Modell und den
einzigen Upstream vor dem Dispatch. Die Schlüsseldatei wurde nicht kopiert;
der vorhandene Schlüssel wurde nur serverlokal im Testprozess eingelesen.

Der eine Auftrag mit `openai/gpt-6-luna` über `azure` wurde abgeschlossen;
der Anbieter meldete **0,000262 USD** bei einer Reservierung von
**3,517499 USD**. Die Antwort hatte den Status `analyzed` und enthielt eine
an den künstlichen Quelltext gebundene Aufgabe. Es wurden keine Lernversuche
angelegt. Das ist ein einzelner technischer und begrenzt fachlicher Befund,
keine umfassende Qualitätsprüfung oder sichtbare Browserabnahme. Die vorherige
Rückfrage wurde nicht durch ein Modell erzeugt. Die isolierten Reservierungs-
und Verbrauchszähler sind nicht die produktiven Zähler; die tatsächlichen
Anbieterkosten fielen dennoch im verwendeten Anbieterkonto an.

Nach dem Test wurde die private temporäre Umgebung einschließlich der
künstlichen Datenbank und der Routenmetadaten entfernt; das Nichtvorhandensein
wurde überprüft. Die Providerrevision blieb 69 und API- und Workerdienst waren
aktiv. Keine produktiven Konfigurationen oder Kontolimits wurden geändert.
