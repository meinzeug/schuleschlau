# Bildkatalog: Zugriffswechsel während der Vorbereitung

Der Bildauftrag konnte nach erfolgreicher Anmeldung auf die Sperre einer
Lernrunde warten. Wurde die Sitzung währenddessen widerrufen, reservierte der
Start anschließend trotzdem noch einen Auftrag. Der Worker prüfte die
Berechtigung vor einem Anbieteraufruf erneut, aber schon der Auftrag und seine
Reservierung waren nach dem Widerruf unerwünscht. Eine künstliche
PostgreSQL-Probe reproduzierte HTTP 202 vor der Änderung.

Der Start sperrt jetzt nach Lernrunde und Kind auch die Sitzung über den
bestehenden nichtblockierenden Prüfpfad. Danach werden zwischengespeicherte
ORM-Daten verworfen und Lernrunde, Familie und Schreibrechte vor Katalogzugriff
oder Reservierung erneut geprüft. Der Sitzungs- und Kindersperrvertrag bleibt
bis zum Abschluss der Transaktion bestehen; eine konkurrierende Sperre führt
zum bewussten Wiederholungsweg.

Isolierte PostgreSQL-Tests ändern Sitzung oder Familienberechtigung während
des Wartens, jeweils mit und ohne bereits vorhandenes öffentliches Bild. Sie
prüfen, dass weder ein neuer Auftrag noch eine Reservierung entsteht. Ein
weiterer künstlicher Test löscht das ursprünglich zugeordnete Kinderkonto über
den regulären Endpunkt: Seine private Runde und sein Bildauftrag verschwinden;
ein anderes berechtigtes Kind kann das ausschließlich aus öffentlicher
Kataloggrundlage erzeugte Bild weiterhin nutzen. Bildinhaltsprüfung und
Katalogrechte bleiben davon getrennt. Es wurde kein realer Anbieter aufgerufen.
