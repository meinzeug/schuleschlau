# Noten-CSV: Berechtigung und gelöschte Noten

In künstlichen PostgreSQL-Rennen enthielt der Noten-CSV-Download noch eine
Note, obwohl diese während des Erstellens gelöscht worden war. Ein zweiter
Gegenlauf lieferte die Datei nach einem bereits abgeschlossenen Entzug der
Familienmitgliedschaft. Die Endpunkte für Notenlöschung und Entzug wurden
dabei tatsächlich verwendet.

Die CSV wird weiterhin ohne lang gehaltene Sperren aufgebaut. Vor Freigabe
werden der Elternbenutzer, seine Sitzung, die konkrete Mitgliedschaft, das Kind
und seine Familie erneut geprüft und kurz gemeinsam lesend gesperrt. Die
ausgegebenen Noten werden in stabiler Reihenfolge in begrenzten Gruppen
gesperrt und mit ihren zuvor ausgegebenen IDs, Revisionen und Inhalten
verglichen. Bei Änderungen, Löschung oder konkurrierenden Sperren wird keine
CSV ausgegeben. Die Transaktion endet vor dem Übertragen der Antwort; ein
späterer Widerruf kann eine bereits freigegebene Antwort nicht zurückholen.
Die unveränderten Tabellenformelschutz- und Filterregeln bleiben erhalten.

Synthetische PostgreSQL-Tests prüfen Entzug, Sitzungswiderruf, Notenänderung
und -löschung während des Aufbaus sowie die Gegenrichtung nach finaler
Freigabe. SQLite prüft bestehende Export- und Filterregressionen. Die
Ergebnisse belegen keinen Schutz für andere Downloads oder Vollständigkeit
später hinzugefügter Noten; der Export gibt eine begrenzte Auswahl aus dem
Zeitpunkt seines Aufbaus wieder.
