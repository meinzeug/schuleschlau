# Grafikposition: Sitzung und Familienrechte beim Speichern

Ein künstlicher PostgreSQL-Gegenlauf zeigte, dass die Sitzung nach ihrer
Prüfung und vor dem Speichern einer grafischen Leseposition widerrufen werden
konnte; die Position wurde dennoch geschrieben. Der Schreibpfad behält seine
Reihenfolge Lernrunde → Kind → Benutzer → Sitzung. Die exklusive Benutzersperre
und die Sitzungssperre werden nicht wartend genommen, damit eine konkurrierende
Kontoaktion keinen Sperrzyklus bildet. Sitzung und Familienzugriff werden
danach erneut geprüft. Die exklusive Benutzersperre serialisiert weiterhin
Positionen desselben Kontos über mehrere Lernrunden.

Künstliche PostgreSQL-Tests prüfen belegte Benutzer- und Sitzungszeilen,
Sitzungswiderruf nach der Prüfung und während wartender Lernrundensperre sowie
den tatsächlichen Mitgliedschaftsentzug in beiden Reihenfolgen. Es werden keine
Aufgaben beantwortet, keine Lernzeit und keine Anbieteraufrufe erzeugt. Die
Tests beziehen sich auf diesen Schreibpfad, nicht auf alle Ansichten.
