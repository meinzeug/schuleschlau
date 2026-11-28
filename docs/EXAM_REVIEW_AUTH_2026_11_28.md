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

Auch für die Klassenarbeitsplanung wurde in isoliertem PostgreSQL ein Widerruf
zwischen letzter Sitzungsprüfung und Commit reproduziert. Die gemeinsame
Planungs-Sperre hält nun nach Child auch Benutzer und Sitzung mit dem bestehenden
NOWAIT-Guard bis zum Transaktionsende und liest danach Rechte und Sitzung neu.
Künstliche Tests decken Eltern- und Kindersitzung, Widerruf beim Warten auf
Child sowie Konflikte beim Anlegen, Ändern und idempotenten Wiederholen ab.
Auch eine Vorbereitung bei belegter Kindersitzung erzeugt weder Job noch
Kostenreservierung.
Dies ist keine Aussage über alle anderen Schreibpfade der Anwendung.
