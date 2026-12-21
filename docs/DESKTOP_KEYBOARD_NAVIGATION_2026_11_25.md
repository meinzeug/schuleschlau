# Desktop-Navigation: Tastaturprüfung vom 25.11.2026

Die eingeklappte Seitenleiste wurde im echten Chrome-Webrunner bei
1280 × 844 Pixeln mit einem künstlichen Kinderkonto auf einem isolierten
lokalen Testserver geprüft. Der bisherige Test suchte eine Schaltfläche mit
exakt dem Namen „Lernen“. Flutter ergänzt in dieser Darstellung die Position
„Tab 2 of 6“; ein Koordinatenklick war deshalb fälschlich als notwendiger
Ersatz dokumentiert worden. Im tatsächlichen Semantikbaum ist das Ziel als
Schaltfläche mit Tabindex und aktuellem Auswahlzustand vorhanden.

Der erweiterte Mehrtageslauf erreicht das Element mit der Tab-Taste, überprüft
Rolle und Auswahlzustand und öffnet die Fachübersicht mit Enter. Die
Fokusanzeige wurde sichtbar kontrolliert. Der Test vergleicht zusätzlich die
vorher und nachher tatsächlich gerenderten Pixel innerhalb des Elements und
prüft einen Kontrast von mindestens 3:1 gegen den Hintergrund. Im
abschließenden Lauf betrug der gemessene Kontrast 7,84:1; berücksichtigt
wurden nur ausreichend häufige veränderte Pixel, keine einzelnen
Antialiasing-Pixel.

![Fokussierte Navigation im künstlichen Testkonto](images/navigation-20261125/fokus-1280.png)

Dies ist ein begrenzter Browser- und Tastaturnachweis, kein Test einer
konkreten Screenreader-Software. Die Ausgabe „Tab 2 of 6“ und die Prüfung
weiterer Navigationsziele, Bildschirmgrößen und Android-Bedienhilfen bleiben
separat zu beurteilen. Der Test verwendet keine echten Kinderinhalte und
keinen externen KI-Anbieter.


## Wiederholung am 27.11.2026

Ein späterer GitHub-Mehrtagefall verfehlte bei 1280 Pixeln nach fünf
simulierten Tagen den Fokus innerhalb der erlaubten Tab-Folge. Die genaue
Ursache ist nicht abschließend belegt. Der Test wartet jetzt vor der
Tastaturnavigation auf die geladene Startaktion und nach jedem Tab auf einen
Browser-Frame, bevor der Fokus geprüft wird. Er verwendet weiterhin echte
Tab- und Enter-Eingaben und misst den gerenderten Fokuskontrast. Drei lokale
isolierte Chrome-Läufe mit künstlichen Konten bestanden, davon zwei parallel.
Dies ersetzt keinen Screenreader- oder realen Gerätetest und belegt für sich
keinen erfolgreichen nächsten GitHub-Lauf.

## Orca im Kinderzugang am 21.12.2026

Codex prüfte die eingeklappte Desktop-Seitenleiste in einem sichtbaren
Chrome-Fenster bei 1280 × 844 CSS-Pixeln. Das Fenster lief in einer eigenen
X11-Sitzung unter Ubuntu 24.04. Ein künstliches Kinderkonto aus dem
[Mehrtagesfall](../backend/tests/test_recall_mobile_browser.py) arbeitete
auf einem isolierten SQLite-Testserver. Der Versuch verwendete den jeweiligen
lokalen Web-Build und den Testaufbau aus `20304c82`. Die öffentliche
Website und echte Konten blieben unberührt.

| Ziel | Historischer Build +321 | Release-Build +352 | Prüfstand +353 |
| --- | --- | --- | --- |
| Heute | Tab 1 of 6 | Tab 1 von 6 | Tab 1 von 6 |
| Lernen | Tab 2 of 6 | Tab 2 von 6 | Tab 2 von 6 |
| Hausaufgaben | Tab 3 of 6 | Tab 3 von 6 | Tab 3 von 6 |
| Wörter | Tab 4 of 6 | Tab 4 von 6 | Tab 4 von 6 |
| Hefte | Tab 5 of 6 | Tab 5 von 6 | Tab 5 von 6 |
| Klassenarbeiten | Tab 6 of 6 | Tab 6 von 6 | Tab 6 von 6 |

Der Vergleichsstand `a33aba96` geht der deutschen Flutter-Lokalisierung
in `c1cb5c96` unmittelbar voraus. In `93307f9b` und `75de62a3` verwendet
die App [deutsche Sprachressourcen](../app/lib/app_localizations.dart).
In Chrome war für +321 und +352 Deutsch eingestellt. Bei +353 lief der
Fokustest ebenfalls auf Deutsch. Für den Wechsel durch alle sechs Ziele
war Englisch (USA) eingestellt. Beide aktuellen Builds behielten die deutschen
Positionen.

### Ablauf und Auswertung

1. Den Web-Build mit der fixierten Flutter-Version und den lokalen
   Webressourcen bereitstellen. Die [Testanmeldung](../qa/recall_mobile_browser.mjs)
   im sichtbaren Chrome mit aktivierter Barrierefreiheit verwenden. Nur
   die lokale Testadresse zulassen und auf die geladene Tagesaktion warten.
2. Erst nach der Anmeldung den deutschsprachigen Bildschirmleser Orca
   starten. Mit der Systemtastatur per Tab vorwärts durch alle sechs Ziele
   gehen. Jeweils die fokussierte Schaltfläche und den Ausgabeauftrag von
   Orca über Speech Dispatcher an eSpeak NG vergleichen.
3. Bei +352 und +353 mit Umschalt+Tab zurückgehen und die Ziele in
   umgekehrter Reihenfolge mit Enter öffnen. Nach jeder Auswahl den
   erwarteten Seitenpfad und `aria-current=true` beim richtigen Ziel
   prüfen. Auf beiden Ständen öffneten alle sechs Ziele. In der
   Navigationsphase gab es jeweils null schreibende API-Anfragen.
   Auf +321 beschränkte sich die Aktivierungsprüfung auf „Lernen“.

Die Steuerung lief einmalig außerhalb des Repositories mit Xvfb, einem
privaten D-Bus und xdotool. Ein Vorlauf ohne Ausgabeaufträge war wegen
eines zeitgleich gestarteten Bildschirmlesers unbrauchbar. Die ausgewerteten
Läufe verwendeten jeweils eine einzelne Orca-Instanz.

Die Tabelle gibt die Positionsangaben aus dem Ausgabestrom wieder.
Der Test filterte die Zielnamen und Positionen am Eingang des Sprachmoduls.
Die lokale Synthese lieferte zu jedem Ziel ein Audiosignal an eine getrennte
Dateiausgabe. Ausgewertet wurden auch die Zeitpunkte und die Audiodaten
zwischen aufeinanderfolgenden Aufträgen. Der Versuch bewertet weder die
Aussprache noch das Hörerlebnis am Lautsprecher. Andere Bildschirmleser,
Eltern- und Verwaltungsansichten sowie physische Geräte stehen separat aus.
