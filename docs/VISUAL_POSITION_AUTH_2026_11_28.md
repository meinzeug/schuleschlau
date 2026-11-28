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

Ein weiterer künstlicher Test belegte, dass der Familienexport zuvor Positionen
des exportierenden Elternkontos ohne Bindung an den ausgewählten Haushalt
ausgab, auch nach Entzug der Mitgliedschaft. Familien- und Kinderexport filtern
nun zusätzlich auf die konkret exportierte Familie beziehungsweise das Kind und
die weiterhin bestehende Berechtigung. Elternpositionen sind an die konkrete
Mitgliedschaft gebunden: Ein Entzug und eine spätere Neueinladung reaktivieren
keine frühere Position. Der Löschjournal-Abgleich setzt beim Entfernen der
alten Mitgliedschaft die Bindung ebenfalls zurück.

Migration 0071 belässt vorhandene Positionen unverändert, trägt für sie aber
keine Mitgliedschaft nach: Aus historischen Zeilen lässt sich nicht beweisen,
ob ein Mitgliedschaftsentzug mit anschließender Neueinladung stattgefunden hat.
Daher bleiben alte Elternpositionen verborgen, bis ausdrücklich eine neue
Position gespeichert wird. Alte Kinderpositionen bleiben für das zugehörige
Kinderkonto sichtbar. Upgrade und Fremdschlüssel wurden auf SQLite und
PostgreSQL getestet; ein Rückschritt ist nicht als verlustfreie Migration
freigegeben. Bestehende gespeicherte Antworten und Lernzeit sind nicht betroffen.
