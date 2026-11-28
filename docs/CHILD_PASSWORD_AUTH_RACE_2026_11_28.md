# Kinderpasswort: erneute Berechtigungsprüfung

Ein bereits begonnener Passwortwechsel konnte nach Verlust der Elternsitzung
oder Schreibberechtigung, Deaktivierung des Elternkontos, Änderung des
Elternpassworts oder Familienwechsel des Kindes noch das Kinderpasswort ändern
und Kindersitzungen widerrufen. Diese Fälle wurden mit künstlichen Konten auf
isoliertem PostgreSQL reproduziert.

Die Änderung prüft nach der Kindersperre Familien-, Benutzer-, Sitzungs- und
ursprüngliche Mitgliedschaftsbindung erneut. Die betroffenen Familien-,
Benutzer-, Sitzungs- und Mitgliedschaftszeilen werden auf PostgreSQL ohne
Warten gesperrt, um bei anderen Sperrfolgen mit 409 abzubrechen. Das
Elternpasswort wird nach der Sperrung erneut geprüft; auch das Kinderkonto und
seine Sitzungen werden vor der Änderung gesichert. SQLite serialisiert durch
die Schreibsperre. Das reguläre Ratenlimit und der ausdrückliche Passwortwechsel
bleiben bestehen.

Die Regression prüft verlorene Autorisierung vor der Änderung und auf
PostgreSQL auch gleichzeitige Änderungen nach der Freigabe sowie einen Konflikt
mit einer bereits gesperrten Familie. Es wurden keine echten Konten oder
Passwörter verwendet. Andere Kontoeinstellungen sind damit nicht insgesamt
auf Parallelität abgenommen.
