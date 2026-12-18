# Vorausbezahlter Familienzugang

Web-Startseite und `/angebote` zeigen die Tarife Start (9,90 €, ein Kind, 300 KI-Schritte), Familie (14,90 €, drei Kinder, 900 Schritte), Familie Plus (24,90 €, fünf Kinder, 1.800 Schritte), jeweils für 30 Tage. Der Administrator kann sie ändern. Kunden sehen ausschließlich den Endpreis und Umfang ihrer bestätigten Bestellfassung. Kein automatisches Abo oder Bankeinzug. Kinder, öffentliche Demos und Play-Clients bieten keine Käufe an.

Unter `/admin/verkauf` tatsächlichen Kontoinhaber, IBAN und Steuerbehandlung hinterlegen; Betreiberadresse und Support stehen in `/admin/settings`. Der Server prüft die IBAN-Prüfsumme, vollständige Angaben, SMTP und Tarifrevision. Ohne diese Voraussetzungen kann auch ein manipulierter Client keine zahlungspflichtige Bestellung anlegen. Die Standardpreise sind als Produktentscheidung vorbereitet; Steuerbehandlung und Betreiber-/Bankidentität können nicht vom Entwickler erfunden werden.

Bestellung nur durch den Familieninhaber: Tarif prüfen, Vertragsbedingungen einschließlich Widerruf lesen, optionalen Beginn vor Ablauf von 14 Tagen ausdrücklich wählen und „Zahlungspflichtig bestellen“. Bankdaten, Preis, Umfang und Vertragsfassung werden unveränderlich gespeichert. Wiederholte Requests mit demselben Schlüssel ergeben dieselbe Bestellung; pro Familie ist nur eine offene Bestellung erlaubt. E-Mail-Annahme wird von tatsächlich beobachtetem Eingang unterschieden. Bei SMTP-Fehler bleiben Bestellung und herunterladbare Bestätigung erhalten; erneutes Senden ist begrenzt möglich.

Der Admin gleicht ausschließlich im tatsächlichen Bankkonto den Zahlungseingang mit dem SCH-Verwendungszweck ab. Exakten eingegangenen Betrag, Buchungstag und eindeutige Bank-Buchungsnummer eintragen und die tatsächliche Prüfung bestätigen. Eine Bankbuchung kann nur einmal zugeordnet werden. Parallele Freischaltungen haben genau einen Gewinner. Der Client kann keinen Bezahltstatus setzen. Unter-/Überzahlungen zuerst außerhalb der App klären.

Freischaltung erzeugt 30 Tage ab tatsächlichem Start, bei Verlängerung desselben Tarifs anschließend an die bisherige Laufzeit. Ohne gewünschten vorzeitigen Beginn frühestens 14 Tage nach Vertragsabschluss. Jeder bezahlte Zeitraum hat einen eigenen atomaren KI-Verbrauchszähler; das Unternehmenslimit gilt weiterhin monatlich. Abgelaufene/erstattete Laufzeiten sperren neue KI-Aufrufe einschließlich wartender Jobs; vorhandene Lerninhalte bleiben zugänglich. Die Demo-Ablauffrist `Family.expires` wird niemals für bezahlte Laufzeiten verwendet. Bestehende Pilotfamilien behalten ihren bisherigen Zugang, bis bewusst ein bezahlter Tarif freigeschaltet wird.

Unbezahlte Bestellungen können Eltern stornieren. Bei bezahltem Widerruf führt der Betreiber die Rücküberweisung selbst durch. Erst die tatsächlich gebuchte vollständige Erstattung dokumentieren; die App sperrt dann die betreffende Laufzeit und löst keine Überweisung aus. Zahlungsbelege bleiben acht Jahre nach Ende des Buchungsjahres erhalten, bei Kontolöschung ohne Familien-/Benutzerzuordnung und ohne Kinderinhalte. Stornierte unbezahlte Bestellungen werden nach 90 Tagen bereinigt. Familienexport enthält die eigenen Bestellinformationen.

Die vorbereiteten Bedingungen ersetzen keine Prüfung der konkreten Betreiber- und Steuersituation. Eine App-Einrichtung ist kein Nachweis dafür, dass diese realen Angaben bereits vollständig hinterlegt sind.


## Isolierter Checkout mit Spielgeld

Mit dem lokal gebauten Web-Bundle, Chrome und bereits installierten QA-Node-Abhängigkeiten:

```sh
SHOP_LOCAL_BROWSER=1 WEB_DIR=/absoluter/pfad/zum/web-build \
  PYTHONPATH=backend python -m pytest -q backend/tests/test_shop_play_money_browser.py
```

Der Browser öffnet nur einen lokalen Testserver mit einer frischen SQLite-Datenbank. Ein künstliches
Elternkonto legt eine Bestellung an. Eine absichtlich falsche Testbuchung wird abgelehnt; erst der
korrekte simulierte Zahlungseingang schaltet 30 Tage frei. Doppelte Zahlungszuordnung bleibt gesperrt,
der Status ist nach erneutem Öffnen sichtbar. Keine echten Bank-, PayPal- oder Mailvorgänge; kein
öffentlicher Shop und kein Produktivnachweis. Die vom Test gespeicherten Bilder enthalten nur
künstliche Daten.
