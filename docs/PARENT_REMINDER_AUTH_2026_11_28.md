# Eltern-Erinnerungen: Sitzung und Familienrechte beim Speichern

In einer künstlichen PostgreSQL-Reproduktion konnte ein Sitzungswiderruf nach
der bisherigen letzten Prüfung und vor dem Commit einer persönlichen
Erinnerungseinstellung erfolgen. Trotzdem wurde die Einstellung gespeichert.
Der gemeinsame Schreib- und Replaypfad verwendet nun nach der Kindersperre
den bestehenden nicht wartenden Benutzer-/Sitzungs-Guard und lädt danach die
Familienberechtigung erneut. Auf eine belegte Sitzung folgt ein Konflikt statt
eines wartenden Transaktionszyklus.

Synthetische PostgreSQL-Tests prüfen den Sitzungswiderruf nach der Prüfung und
während einer wartenden Kindersperre sowie belegte Sitzungen beim Speichern und
Wiederholen. Beim tatsächlichen Familienmitgliedschaftsentzug werden beide
Sperrreihenfolgen geprüft: Erfolgt die Speicherung zuerst, deaktiviert der
anschließende Entzug die persönliche Einstellung; erfolgt der Entzug zuerst,
entsteht keine Einstellung. Die Tests lösen keine Push-Zustellung aus und sind
kein Nachweis für alle anderen Authentifizierungspfade.
