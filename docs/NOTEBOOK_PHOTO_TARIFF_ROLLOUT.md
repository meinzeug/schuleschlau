# Foto-Lernstart: Tarif-, Abrechnungs- und Rolloutprüfung

## Nachweise getrennt erfassen

- **Tarif vor Versand:** Die konservative Reservierung gilt für beide
  Lesungen desselben künstlichen Bildes zusammen (höchstens 3,60 EUR
  einschließlich Gebührenreserve). Sie ist weder eine Buchung noch eine
  Garantie für die Abrechnung des Anbieters.
- **Anbieterabrechnung:** Jede Antwort oder nachträglich zugeordnete
  Generation bestätigt die Modellkosten dieser Lesung. Aufladegebühren
  entstehen beim Guthabenkauf und sind darin nicht enthalten.
- **Fachliche Abnahme:** Das künstliche Foto muss in beiden Lesungen
  unabhängig die zwei Gleichungen für neun und sieben Viertel ergeben.
  Lesbares Schema, gleicher Foto-Digest und kein Fehlercode genügen nicht.
- **Browserabnahme:** Einwegtest von Upload über zwei echte Lesungen und
  brauchbare Lernrunde bis zum Wiederöffnen ohne normalen Elternklick.
  Ein erfolgreicher isolierter Adapter oder zwei simulierte Antworten
  sind kein Nachweis dieses Ablaufs.

## Tarifdatei und Abrechnung

Vor dem Einsatz aktualisierte öffentliche Azure-Tarifdatensätze für beide
freigegebenen Modellvarianten atomar für den tatsächlichen API- und
Worker-Dienst bereitstellen. Die Prozesse lesen dieselbe Datei
`/etc/schulpilot/photo-tariff.json` aus einem vertrauenswürdigen Verzeichnis.
Unveränderte Preise dürfen neu beobachtet werden; eine Preisänderung ersetzt
nicht die Bindung eines schon reservierten Fotopaars. Lesbarkeit für beide
Dienstkonten und Verhalten bei absichtlich veraltetem Stand zuerst im Labor
belegen. Flags `NOTEBOOK_PHOTO_PAIR_BUDGET_ENABLED` und
`NOTEBOOK_PHOTO_TARIFF_PATH` bleiben im nicht freigegebenen Livebetrieb aus.

Ein aktueller öffentlicher Prozentsatz belegt keine historische Aufladegebühr.
Nur dem konkreten Guthaben zugeordnete, authentische Gebühren als Ist-Kosten
buchen. Der Admin-Endpunkt zur Belegregistrierung startet ein Guthabenlos
als unbenutzt und datiert es bei Aufnahme. Deshalb vorhandene historische
Aufladungen nicht pauschal als neue, unbenutzte Lose importieren. Bei fehlender
Zuordnung bleibt die erste All-in-Buchung offen; der normale zweite Aufruf
darf nicht durch eine Schätzung, eine Nullbuchung oder manuell gesetzten
Status ausgelöst werden. Ein möglicher künftiger Sicherheitsbetrag muss
im Ledger separat bleiben und darf die Ist-Buchung nicht ersetzen.


### Guthaben ohne PDF nachvollziehen

Für ein vorhandenes Guthabenlos aus derselben Anbieterabrechnung genügen
nachprüfbare Textangaben: Kennung des Anbieters, gutgeschriebener USD-Betrag,
separater Gebührenanteil (und gegebenenfalls Steuern oder
Zahlungsdienstkosten) sowie der belegte bisher verbrauchte Betrag oder
Restbetrag. Den Kontostand zum selben Stichtag unabhängig abgleichen.
Eine Bruttozahlung oder eine getrennte Umrechnung von USD in EUR ist
kein Nachweis über die Gutschrift oder die Aufladegebühr. Bei Unsicherheit
nicht importieren; insbesondere kein historisches Los über den Endpunkt
für unbenutztes Guthaben neu anlegen.

Der Teststand prüft vor der ersten Lesung die Abdeckung beider Reserven
anhand belegter Guthabenlose samt möglicher Gebühren. Nach der ersten
Lesung prüft er die verbleibende Deckung der Gegenprobe erneut. Der
bereits bestätigte Ist-Beleg der ersten Lesung bleibt zusätzlich nötig.
Parallele Verbräuche können die Deckung verändern; der Vorabcheck ist
kein Versprechen über eine spätere Buchung. Die Karten-Mindestgebühr
kann den Prozentaufschlag übersteigen: $0,80 auf $5 entsprechen 16 %.
Den Puffer nicht pauschal als Ist-Gebühr buchen oder eine zu hohe Gebühr
durch Umetikettieren des Buchungsstatus umgehen.

Für den späteren echten Browsertest im Protokoll nur Foto-Hash, Ergebnis
beider Lesungen, gebuchte Beträge (Inferenz und Gebührenanteil separat),
Nachweis für dieselbe Reservierung sowie Starten und Wiederöffnen
notieren. Keine Zahlungsdaten, Anbieter-Schlüssel oder Bilder von Kindern
in das Projektprotokoll übernehmen.

## Aktivieren und Rückweg

1. Freigegebenes Bundle und Migrationsstand, Tarifbereitstellung und die
   beiden Dienstkonfigurationen gegeneinander prüfen. Sicherstellen, dass
   der reguläre Rückweg im konkreten Ziel-Release verfügbar ist.
2. Isoliert mit künstlichem Material auch unleserliche und widersprüchliche
   Antworten sowie doppelte oder veraltete Abrechnungsreferenzen prüfen.
   Keine echten Schülerdaten für die technische Abnahme verwenden.
3. Erst nach Gebührennachweis und echter Browserabnahme im regulären
   Rollout für berechtigte Konten einschalten. Aktivierung anhand des
   vollständigen Ablaufs prüfen, nicht allein anhand einer Flag-Änderung.
4. Bei Rücknahme zuerst neue Fotoaufträge stoppen, Schreiber wie im
   Deployment vorgesehen sperren und markierte Aufträge abgleichen. Alte
   Worker dürfen keine offenen Paare übernehmen, deren Kennzeichnung
   sie nicht verstehen. Bei fehlender oder uneindeutiger Abnahme
   den Rückweg abbrechen und die Daten unverändert bewahren.
