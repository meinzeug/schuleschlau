# Isolierter Echtlauf: automatische Folgeetappe und Sperren

Stand: 28.11.2026, Code `b47a76ec`. Ein lokaler Test verwendete ausschließlich
den künstlichen Foto- und Haushaltssatz aus
`backend/tests/test_auto_followup_real_ai_optin.py`. Die Anbieterrouten wurden
vorab für diesen Test befristet eingerichtet; die Aufträge verwendeten die
regulären Reservierungen und Abrechnung. Die folgenden Beträge sind tatsächlich
gemeldete OpenRouter-Kosten in USD, keine Schätzungen:

| Auftrag | Modell | Ergebnis | Kosten |
| --- | --- | --- | ---: |
| Fotoerkennung | Luna | abgeschlossen | 0,001348 |
| Gegenprüfung | Sol | abgeschlossen | 0,016362 |
| Lernpaket | Sol | abgeschlossen | 0,045352 |
| Automatische Folgeetappe | Sol | fehlgeschlagen | 0,040000 |
| **Gesamt** | | | **0,103062** |

Die zwei Erkennungsaufträge wurden abgeschlossen, die künstliche Seite bestätigt
und eine Einstiegsrunde gespeichert. Der Lernplan enthielt anschließend zwei
Mathematikblöcke: einen gespeicherten Lernblock und eine Verständnisetappe mit
je zwei geplanten Aufgaben. Die Folgeetappe wurde automatisch reserviert; ein
zusätzlicher manueller Start wurde nicht ausgeführt. Sie scheiterte nach dem
Anbieteraufruf mit der datensparsamen Diagnose `visual / number_evidence`.
Es wurden keine Antworten gespeichert. Ein Wiederholungsauftrag wurde nicht
ausgelöst. Dieser Lauf beweist weder eine vollständige Folgeetappe noch eine
Browser- oder geräteübergreifende Abnahme.

Ein temporärer lokaler Zähler beobachtete zwei OCR-Veröffentlichungsprüfungen,
zwei Aufrufe der Provider-Revisionssperre und fünf der Installationssperre. Dies
belegt nur das Erreichen dieser Funktionen in einem SQLite-Einzelprozess, nicht
deren Korrektheit bei konkurrierenden PostgreSQL-Transaktionen.

Die temporäre Datenbank ist nicht mehr vorhanden und die Modellausgabe wurde
nicht gespeichert. Daher sind weder die konkrete Grafikzahl noch die tatsächlich
aktivierte Aufgabenbindung nachträglich feststellbar. Die statische Codeprüfung
zeigt: Der optionale Bruchproduktplan bindet, sofern seine Quellenregel zutrifft,
die Aufgaben an `math_tasks`; ein entsprechender vorbereiteter Grafikvertrag
für diese Produkte existiert nicht. Der vorhandene Erweiterungsvertrag gilt nur
für andere Etappen. Der allgemeine Bruchrenderer unterstützt Zähler höchstens
so groß wie der Nenner und kann damit nicht alle unechten Produkte darstellen.
Die Zahlenevidenzprüfung bleibt unverändert: Modellwerte müssen grundsätzlich
in Beleg oder Aufgabenstellung stehen. Eine Fehlermeldung dieser Klasse belegt
allein nicht, ob ein berechneter Ergebniswert oder eine erfundene Zahl vorlag.

Testgeheimnisse und die befristete Routendatei wurden entfernt. Es gab keinen
Produktivdatenzugriff und keinen Deployment-Schritt.
