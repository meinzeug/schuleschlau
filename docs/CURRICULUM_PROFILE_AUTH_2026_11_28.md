# Schulprofil: Berechtigungen während des Speicherns

Bei einer künstlichen PostgreSQL-Probe konnte eine Elternsitzung nach der
letzten Prüfung und vor dem Commit widerrufen werden, während eine Änderung
von Klassenstufe und Lehrplanprofil trotzdem gespeichert wurde. Der bestehende
Schreibpfad sperrt nun nach Kind und dessen Benutzerzeile auch den handelnden
Benutzer und dessen Sitzung über den vorhandenen nicht wartenden Guard. Vor
dem Speichern und idempotenten Wiederholen werden Sitzung und Familienrechte
erneut gelesen.

Synthetische PostgreSQL-Tests prüfen Widerruf nach der Prüfung, während einer
wartenden Kindersperre und bei belegter Sitzung sowie den tatsächlichen
Familienmitgliedschaftsentzug in beiden Sperrreihenfolgen. Bleibt eine andere
Kontoaktion aktiv, scheitert der Schreibversuch kontrolliert ohne Speicherung.
Diese Prüfung betrifft das Schulprofil und beansprucht keine vollständige
Abdeckung anderer Einstellungen.
