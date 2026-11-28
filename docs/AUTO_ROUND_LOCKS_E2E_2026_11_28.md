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

Die vorübergehend außerhalb der Sandbox wiedergefundene Testdatenbank erlaubte
eine nachträgliche Rekonstruktion mit der gespeicherten künstlichen Quelle und
dem ursprünglichen Code `b47a76ec`: Die Quellenregel traf zu und der spezielle
Bruchproduktplan plante zwei Aufgaben. Ein entsprechender vorbereiteter
Produktgrafikvertrag existierte damals nicht. Die ursprüngliche Modellausgabe
wurde nicht gespeichert; die konkret beanstandete Zahl bleibt unbekannt. Der
vorhandene Erweiterungsvertrag gilt nur
für andere Etappen. Der allgemeine Bruchrenderer unterstützt Zähler höchstens
so groß wie der Nenner und kann damit nicht alle unechten Produkte darstellen.
Die Zahlenevidenzprüfung bleibt unverändert: Modellwerte müssen grundsätzlich
in Beleg oder Aufgabenstellung stehen. Eine Fehlermeldung dieser Klasse belegt
allein nicht, ob ein berechneter Ergebniswert oder eine erfundene Zahl vorlag.

## Wiederholung mit gebundener Produktgrafik

Mit Stand `8bbee0ca` wurde der gesamte Ablauf einmal in einer neuen isolierten
SQLite-Datenbank mit demselben fest definierten künstlichen Foto wiederholt.
Die ausschließlich für diesen Test erstellte Route verwendete aktuelle
öffentliche OpenRouter-Endpunktdaten, den festen Azure-Endpunkt, reguläre
Reservierungen von jeweils 0,50 USD und den separat eingelesenen Schlüssel im
Prozessspeicher. Die Bildkostenannahme war eine Testschätzung, keine Zusage
eines Rechnungsmaximums. Keine Anbieterkonfiguration oder Daten aus der
Produktionsinstallation wurden kopiert. Die tatsächlichen gemeldeten Kosten:

| Auftrag | Modell | Ergebnis | Kosten USD |
| --- | --- | --- | ---: |
| Fotoerkennung | Luna | abgeschlossen | 0,001054 |
| Gegenprüfung | Sol | abgeschlossen | 0,016480 |
| Lernpaket | Sol | abgeschlossen | 0,045682 |
| Automatische Folgeetappe | Sol | abgeschlossen | 0,030832 |
| **Gesamt** | | | **0,094048** |

Die bestätigte Quelle führte zu einer gespeicherten Einstiegsrunde und genau
einer automatisch gestarteten Folgeetappe mit jeweils zwei Aufgaben. Der
Produktplan traf zu und legte zwei Aufgaben fest; der Produktgrafikvertrag
band zwei Lösungsgrafiken und zwei mögliche Einführungsdarstellungen. Alle
vier Aufgaben, Musterlösungen und Hinweise wurden anhand des künstlichen
Quellstoffs fachlich geprüft. Der Produktweg erzeugte die korrekten Ergebnisse
`30/9` und `3/7`; eine Frage verlangte dabei nur den Zähler `3`. Die zugehörigen
Grafiken zeigten für `30/9` drei volle Ganze und `3/9` sowie für `3/7` drei
markierte Siebtel. Hinweise nannten die Endlösungen nicht ausdrücklich.

Die serverseitige Projektion verbarg die Lösungsgrafiken vor der Antwort und
stellte sie nach Abschluss zur Verfügung. Zusätzlich wurde der neu gebaute
Webstand in lokalem **Chromium im Headless-Modus mit 390 × 844 CSS-Pixeln**
bedient. Die KI war für diese Browserprüfung ausgeschaltet. Die Erklärung
und der Hinweis wurden geöffnet; die erste künstliche Aufgabe wurde mit `30/9`
beantwortet. Die Oberfläche meldete „Mit Tipp gelöst“; der gespeicherte
künstliche Versuch war `correct` und `assisted=true`. Danach wurde die
Lösungsgrafik geöffnet und bis zum korrekten Restanteil gescrollt. Die zweite
Aufgabe und der Ergebnisabschluss wurden im Browser nicht beantwortet.
Screenshots des künstlichen Durchlaufs:

- [Hinweis](evidence/auto-round-product-2026-11-28/schuleschlau-e2e8bbee-390-help.png)
- [Rückmeldung mit Hilfe](evidence/auto-round-product-2026-11-28/schuleschlau-e2e8bbee-390-feedback.png)
- [Lösungsgrafik: Ganze](evidence/auto-round-product-2026-11-28/schuleschlau-e2e8bbee-390-product-graphics.png)
- [Lösungsgrafik: Rest](evidence/auto-round-product-2026-11-28/schuleschlau-e2e8bbee-390-product-graphics-remainder.png)

Die vier großen Grafik-Cards stehen im mobilen Dialog untereinander. Für die
Gesamtdarstellung ist längeres Scrollen nötig; eine kompaktere, trotzdem
zugängliche Darstellung wurde anschließend ergänzt. Der Lauf ist
kein Nachweis für beliebige Modellformulierungen oder ein natives Android-Gerät.

Die ergänzte Darstellung wurde separat mit dem tatsächlichen Flutter-Widget
`LearningExplanation` und einer ausschließlich künstlichen, bereits
freigegebenen `30/9`-Lösung im lokalen Headless-Chrome bei 390 × 844
CSS-Pixeln sichtbar geprüft. Die [kompakte Ansicht](evidence/auto-round-product-2026-11-28/compact-390.png)
zeigt drei Ganze und drei Neuntel gemeinsam. Durch tatsächlichen Klick auf
„Einzelteile ansehen“ erschien die [Ansicht der 30 Neuntel](evidence/auto-round-product-2026-11-28/individual-390.png).
Die nachbaubare Vorschau liegt unter `app/test/fixtures/fraction_product_390_preview.dart`;
sie stellt nur den bereits aufgedeckten Widgetzustand dar und hat keine API,
keinen Benutzerzugang und keinen Anbieteraufruf. Sie ersetzt keine vollständige
erneute Browserprüfung der Lernrunde oder Prüfung auf einem Android-Gerät.

Die temporären Testdatenbanken, Browserdaten, Routendatei und Testprozesse
wurden nach der Prüfung entfernt. Es gab keinen Produktivdatenzugriff und
keinen Deployment-Schritt.
