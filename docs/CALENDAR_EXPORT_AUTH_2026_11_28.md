# Privater Terminkalender: Rechte und gelöschte Aufträge

Bei künstlichen PostgreSQL-Tests lieferte der Kalenderdownload nach einem
bereits bestätigten Familienentzug weiterhin eine Datei. Ebenso blieb ein
während des Kalenderaufbaus gelöschter Lernauftrag in der ausgegebenen Datei.
Beide Fälle wurden mit den tatsächlichen Entzugs- beziehungsweise
Löschendpunkten und ausschließlich synthetischen Daten nachgestellt.

Der Kalendertext wird ohne lang gehaltene Sperren erstellt. Vor seiner Freigabe
werden Elternkonto, Sitzung, konkrete Mitgliedschaft, Kind und Familie sowie
die enthaltenen Aufträge unter kurzen gemeinsamen NOWAIT-Sperren erneut
geprüft. IDs, Revisionen und alle für den Kalender verwendeten Auftragswerte
müssen noch übereinstimmen. Danach endet die Transaktion vor der Übertragung;
ein späterer Widerruf kann eine bereits freigegebene Datei nicht zurückholen.
Parallele Kalenderdownloads bleiben möglich. Der Export ist weiterhin eine
statische Auswahl aus seinem Erstellungszeitpunkt; nachträglich hinzugefügte
Termine werden nicht als enthalten behauptet.
