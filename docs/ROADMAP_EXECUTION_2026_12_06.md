# Roadmap-Arbeitsstand vom 6. Dezember 2026

Ausgangspunkt ist GitHub `main` auf `7ca93aa4b50b82e0d82199aeed92a8e5421b518c`.
Der unveränderte lokale Checkout stand auf `13632814`, 904 Commits zurück.
Die neue Arbeit erfolgt deshalb in einem getrennten Arbeitsbaum auf dem
abgeglichenen Stand. Die [Roadmap](../ROADMAP.md) bleibt die verbindliche
Checkliste. Zum Start waren 32 Hauptpunkte offen. Kein Hauptpunkt wird allein
durch einen Teiltest, eine Dokumentationskorrektur oder einen Build geschlossen.

## Abnahmereihenfolge

| Block | Nächster belastbarer Nachweis |
| --- | --- |
| Automatische Heftrunden und Fachzahlen | Fehlernavigation und Quellenbindung auf beiden Datenbanken, dann sichtbarer Weg von der bestätigten künstlichen Seite zur passenden vorbereiteten Runde. Vorhandene reale Anbieterbelege nach Fach und Schritt getrennt führen. |
| Restore, Deployment und Lebenszyklus | Isolierte Sicherungs-, Lösch- und Rückkehrtests; anschließend gesondert ein belegter Journal-Ausgangspunkt, koordinierte Writer-Sperre und vollständiger Rückkehrnachweis. Ein grüner Monitor oder leere Outbox reichen nicht. |
| Fachqualität, OCR, DACH, Prüfungen, Erklärmedien und Schulbuddy | Bestehende Referenzfälle nach Fach, Schulstufe und Quellenrevision abgleichen, fehlende Fälle mit künstlichen Materialien prüfen; Fachsichtung getrennt dokumentieren. |
| MediaExplorer | Öffentliche Suchmetadaten, Redaktion, Gültigkeit und kindgerechten Abruf getrennt prüfen. Ungeprüfte Inhalte oder echte Providerdaten nicht aus einem Adaptertest freigeben. |
| Kinderbedienung, Sprache, Echtzeit und Android | Reproduzierbare Browserwege bei schmaler Ansicht und großer Schrift; native Bedienung, Ton, sichtbare Zustellung und beaufsichtigte Nutzung getrennt auf den vorgesehenen Geräten abnehmen. |
| Kapazität, Lieferkette und Wartung | Dokumentierte Lastprofile und Schwellen gegen isolierte Messungen prüfen; verbleibende Laufzeitkomponenten mit Version, Sicherheits- und Lizenzbefund nachvollziehbar inventarisieren. |
| Datenschutz, unabhängige Prüfung und Freigabe | Datenflüsse und Prüfunterlagen vorbereiten. Unabhängige Bewertungen, öffentliche Freigabe, Play und Verkauf nicht aus eigenen technischen Tests ableiten. |

Für jeden Abschluss verlinkt die Roadmap den Quellstand und den konkreten
Abnahmebeleg. Dauerbetrieb, Live-Schreibzugriff, eine Beobachtung mit Kindern
und unabhängige Freigaben sind keine automatischen Nebenwirkungen dieser lokalen
Arbeit.

## Erste überprüfte Änderungen

- Der fehlgeschlagene automatische Heftrundenauftrag bietet den Weg zurück
  zur Heftseite nur noch bei eindeutiger Auftragsherkunft und einer aktuellen
  bestätigten Quelle an. Künstliche Fälle prüfen veränderte Herkunft,
  ungeeignete Auftragskennung, doppelte Verknüpfung sowie gültige alte und
  neue Aufträge über den authentifizierten Lern- und Auftragsendpunkt.
  Mit der Änderung bestanden 54 SQLite-Fälle zu Lernstatus und Fachzahlen
  (ein Test übersprungen). Fünf gezielte SQLite-Fälle zur Fehlernavigation
  bestanden zusätzlich nach Ergänzung der Altauftragsprüfung.
  Der breitere Lauf für Lernstatus, Ergebnisbindung und Autoritätswechsel
  bestand auf isoliertem PostgreSQL mit 72 Fällen. Eine künstliche
  Herkunftsabweichung war vor der Korrektur reproduzierbar.
- Die Teilnachweise mit echten künstlichen Beispielen zu
  [Fachzahlen](SUBJECT_ROUND_COUNTS_PROVIDER_PROBE.md) sind jetzt in der
  Roadmap verlinkt; kein erneuter bezahlter Aufruf war dafür nötig.
- [YouTube-Metadaten](MEDIA_METADATA_VALIDATION_2026_12_06.md):
  widersprüchliche Veröffentlichungsdaten und nicht normgerechte Laufzeiten
  werden aussortiert. Je 31 isolierte SQLite- und PostgreSQL-Fälle bestanden.
  Dies schaltet keine Medienrecherche frei.
- [Restore und Rückweg](ROADMAP_RESTORE_RELEASE_2026_12_06.md):
  isolierte Tests mit protokollierter Ausnahme; die historische
  Journalvollständigkeit und der praktische Rückweg bleiben offen.
- [Nutzer- und Betriebsdokumentation](ROADMAP_DOCUMENTATION_AUDIT_2026_12_06.md):
  korrigierte Einrichtungs-, Lern- und Rückkehrhinweise; eine unabhängige
  Erprobung durch neue Lesende bleibt offen.


## Zusammenführung der lokalen Entwicklung

Die aktive Arbeitskopie liegt jetzt in `~/schuleschlau`. Ihr Hauptzweig stammt
aus einem frischen Klon, und die lokale Roadmap-Arbeit baut auf demselben
GitHub-Stand auf. Der bisherige lokale Hauptzweig ist ein Vorfahr davon; dort
gab es keine zusätzlich zu mergenden Commits. Alle 147 alten Branch-Spitzen
sind unter `lokal-schulpilot/` anhand der Objekt-IDs übernommen. Weitere 14
Entwicklungs- und Remote-Referenzen wurden getrennt erhalten.

Von 357 lokalen Commits, deren ursprüngliche IDs nicht in GitHub-`main`
liegen, haben 148 einen identischen Patch im verglichenen GitHub-Verlauf.
Für den jüngsten Arbeitsblock vom 28./29. November sind es 30 von 31. Der
verbleibende Commit `09aaa6d2` ist der separat auf GitHub gesicherte,
ausdrücklich noch nicht freigabefähige
[Anschlussrunden-Prototyp](https://github.com/meinzeug/schuleschlau/blob/09aaa6d2ec92d048047771595c286a082718b87b/ANSCHLUSSRUNDEN_PLAN.md).
Die übrigen 208 noch nicht als identisch belegten Commits sind ältere
Entwicklungsstände; fehlende Patch-Gleichheit ist kein Nachweis fehlender
Funktionen. Darunter sind alternative synthetische Restore- und
Betriebsversuche. Diese Stände bleiben verfügbar und werden nach Baugruppe
gegen die heutige Implementierung abgeglichen, nicht gesammelt in den
Hauptzweig gemischt.

Für die Anschlussrunden gilt als nächste überprüfbare Etappe: die gewählte
Fachzahl beim Auftrag fest binden, die bestehenden exakten Ziel- und
Aufgabenpaare schützen und für jeden zusätzlich freigegebenen Pfad eigene
belegte Aufgabenkerne prüfen. Mehr Aufgaben ohne ausreichende
Quellengrundlage bleiben ausgeschlossen. Die alte Zweier-Runde und ihre
Bestandsantworten bleiben unverändert, bis der neue Pfad nachweislich trägt.

## Teststand nach dem Umzug

Der festgeschriebene JavaScript-Webbuild gelang. Die bekannte
WebAssembly-Warnung von `flutter_tts` bleibt offen; es wurde kein
Wasm-Build erfolgreich geprüft. Im neuen Klon bestanden 15 Flutter-Fälle
für Heftrundenstatus und Fehleransicht, zwei isolierte Browser-Prüfungen
des Heftwegs sowie 67 SQLite-Fälle zu Heftrunden und dem Medienadapter
(ein Fall übersprungen). Dabei wurden künstliche Konten und keine echten
Anbieteranfragen verwendet.

Die sieben roten Abrechnungstests aus dem
[GitHub-Lauf zu 7ca93aa4](https://github.com/meinzeug/schuleschlau/actions/runs/46238618277/job/141270300879)
wurden lokal zusammen reproduziert. In `d5236f82` wurde nur die
Test-Ersatzfunktion an den bereits vorhandenen Parameter
`question_count` angepasst. Die Unterscheidung zwischen sicher vor
Versand abgebrochenen Aufträgen und nicht belegbaren Kosten bleibt
unverändert. Danach bestanden 27 SQLite-Fälle der Abrechnungs- und
Fachzahlmodule sowie alle elf betroffenen Abrechnungsfälle auf isoliertem
PostgreSQL. Das ist kein neuer vollständiger GitHub-CI-Lauf.
