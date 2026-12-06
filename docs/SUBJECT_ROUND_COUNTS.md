# Fachbezogene Aufgabenzahl

Eltern können je Kind und stabiler Fach-ID zwei bis fünf Aufgaben pro
Lernrunde vorgeben. Fehlt der Eintrag, gilt die bisherige Automatik. Öffentliche
und zur eigenen Familie gehörende private Fach-IDs sind erlaubt; fremde und
gelöschte IDs werden abgewiesen. Die Einstellung ist Teil der versionierten
Elternvorgaben; ältere Clients, die das Feld nicht senden, löschen sie nicht.

Die Vorgabe gilt für neu reservierte Heftauswahl, automatische Einzelhefte,
neue paketierte Heftgruppen und unbegonnene Lernwegblöcke. Für Heftauswahl
prüft der neue Client den angezeigten Wert vor dem Auftrag; der Server
vergleicht ihn unter Kindersperre und bewahrt explizit gebundene idempotente
Wiederholungen. Geänderte Pläne oder Quellen verhindern die Veröffentlichung
eines laufenden Paket-/Lernwegauftrags. Bereits vorhandene Runden, Antworten
und abgeschickte Aufträge werden nicht überschrieben. Passt eine nachträglich
geänderte Zahl wegen der bestehenden 120-Aufgaben-Grenze nicht in einen alten
Plan, wird ein abweichender neuer Auftrag abgewiesen. Unterschiedliche
Fachidentitäten in einer Gruppe werden nicht anhand ähnlicher Namen erraten.

Die Einstellungen erzeugen beim Speichern keine KI-Aufträge. Gezielte
Anschlussübungen haben noch ihr bestehendes Schema mit exakt zwei fachlich
gebundenen Aufgaben; Klassenarbeitspläne und Vokabellernmodi behalten eigene
explizite Aufgabenzahlen. Diese Modi werden durch diesen Teilstand nicht auf
die Fachzahl umgestellt. Bei unbekannter Fachidentität bleibt die bisherige
Automatik erhalten. Es erfolgt keine Zusage über die erfolgreiche Erzeugung
jeder Anzahl für jeden Fachplaner: Die [isolierte Anbieterprobe](SUBJECT_ROUND_COUNTS_PROVIDER_PROBE.md)
belegt den Mathe-Einstieg mit fünf Aufgaben sowie zwei Biologierunden mit
je zwei Aufgaben. Der Mathe-Testlauf endete wegen der nicht vorhandenen
Folgeetappe formal mit einem Fehler. Andere Fächer, Grafiken und Geräte
sind damit nicht abgenommen. Die optionalen Tests unter
`test_subject_counts_real_ai_optin.py` laufen nicht ohne ausdrücklichen Opt-in,
nur mit fest definiertem künstlichem Material und isolierter Testdatenbank.
