# Klassenarbeits-Nacharbeit: Rechte während der Verarbeitung

In isoliertem PostgreSQL ließ sich ein Sitzungswiderruf nach der Prüfung der
Arbeit und ihrer Seiten, aber vor dem Speichern eines neuen Auftrags oder des
KI-Berichts committen. Die bisherigen Child- und Quellenprüfungen schützten
die Seitenrevision, sperrten aber die Sitzung für diese Transaktion nicht.

Schreibende Zugriffe auf die Nacharbeit verwenden nun nach der Kindersperre
den bestehenden nichtblockierenden Benutzer-/Sitzungs-Guard. Danach werden
Arbeit, Kind und Familienberechtigung erneut geladen; erst anschließend wird
der Quellenstand geprüft oder gespeichert. Die Sperre wird nicht während des
Anbieteraufrufs gehalten. Nach dessen Rückkehr erfolgt dieselbe Prüfung erneut.

Künstliche PostgreSQL-Tests prüfen Sitzungswiderruf und Kontodeaktivierung
während Anlegen und Ergebnisablage sowie einen Konflikt mit einer bereits
gesperrten Benutzerzeile. Eine echte Eltern-Seitenbestätigung wartet im Test
auf die Ergebnisablage; nach ihrer neuen Quellenrevision zeigt die App den
älteren Bericht als veraltet und blendet seine Aufgaben aus. Die bestehenden
Tests zur Quelländerung während des Anbieteraufrufs bleiben ergänzend nötig.
Diese Tests verwenden keine realen Klassenarbeiten und keinen echten Anbieter.
