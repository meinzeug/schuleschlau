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
