# Familienberechtigung beim Einladungswiderruf

Ein begonnener Widerruf einer Einladung durfte nach dem Verlust der
Elternsitzung oder der Eigentümerberechtigung nicht mehr erfolgreich sein.
Zuvor wurde nur vor dem Ändern geprüft; eine konkurrierende Transaktion konnte
danach die Sitzung oder Mitgliedschaft ändern, während die Einladung trotzdem
als verwendet markiert wurde.

Der Widerruf merkt sich die ursprünglich geprüfte Mitgliedschaft und prüft sie
vor der Änderung erneut. Auf PostgreSQL werden Token, Familie, Benutzer,
Sitzung und Mitgliedschaft in dieser Reihenfolge gesperrt; bei Konflikten
wird ohne Warten abgebrochen. Die Reihenfolge berücksichtigt insbesondere das
Token vor der Familie, wie beim Annehmen einer Einladung und beim Löschen eines
Kontos. SQLite serialisiert über seine Schreibsperre. Ein später neu erteiltes
Eigentümerrecht reaktiviert keinen zuvor begonnenen Auftrag.

Die synthetischen Tests prüfen Sitzungswiderruf, Rechteänderung, Entfernung und
Neuanlage der Mitgliedschaft vor dem Widerruf sowie auf PostgreSQL konkurrierende
Sitzungs-, Mitgliedschafts- und Tokenänderungen nach der Sperrung. Sie beweisen
keine allgemeine Abnahme aller Einladungspfade oder des E-Mail-Versands.
