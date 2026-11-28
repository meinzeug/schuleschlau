# Isolierter KI-Test einer automatischen Folgeetappe

Am 28.11.2026 wurde ein vollständig künstlicher Mathe-Schultag in einer lokalen, getrennten SQLite-Datenbank mit eigenem Kind und lokalem Worker geprüft. Die 129 Wörter umfassende künstliche JPEG-Seite behandelt Brüche mit ganzen Zahlen; SHA-256 `8e1a2fd20996e8c9b3ba41f10bf7e6f1067c1659a3be8b045ad3795d74541f43`. Es wurden keine echten Kinderfotos, -antworten oder Produktionsdaten in die Testdatenbank kopiert. Der Anbieterschlüssel blieb ausschließlich im Prozessspeicher; die normalen Kontingentreservierungen und unveränderten Providergrenzen galten auch im Test.

Der erste reale Lauf verwendete den normalen Kinder-API-Weg mit genau einem expliziten Foto-Abgabe-POST. Die Erkennung, das Lernpaket und eine **zusätzliche** `study_block`-Folgeetappe liefen anschließend automatisch über den regulären Worker, ohne weiteren Erzeugungs-POST. Zwei OCR-Aufträge, Paket und Folgeetappe wurden abgeschlossen. Zwei gespeicherte, noch nicht begonnene Runden verweisen auf die bestätigte Quellenrevision; Versuche und Lernzeit blieben leer.

| Auftrag | Modell | Kosten USD | Kostenquelle |
| --- | --- | ---: | --- |
| OCR | `openai/gpt-6-luna` | 0,001273 | generation |
| OCR-Gegenprüfung | `openai/gpt-6.1-sol` | 0,015678 | reported |
| Paket | `openai/gpt-6-luna` | 0,004232 | reported |
| automatische Folgeetappe | `openai/gpt-6.1-sol` | 0,044414 | reported |
| Gesamt | | **0,065597** | |

Der technische Erfolg war keine fachliche Abnahme: Die Folgeetappe erklärte das Kürzen, fragte aber zweimal nur nach dem Zähler jeweils eines anderen Bruches. Sie übte weder das erklärte Verfahren noch das eigentliche Multiplikationsziel. Ursache: Die Folgeetappenplanung verteilte allgemein formulierte Aktionen; der vorhandene Bruchplaner erkannte hier nur Zähler/Nenner und plante deshalb zwei rein formale Fragen. Die Duplikatprüfung unterscheidet diese Texte wegen der unterschiedlichen Zahlen.

Die neue spezielle Planung greift nur für eine ausdrücklich im selben Quellabschnitt formulierte Regel, bei der der Zähler mit einer ganzen Zahl multipliziert wird und der Nenner unverändert bleibt, sowie nur für die passende Mathematik-Verstehensetappe. Sie plant zwei verschiedene Handlungen: den Ergebnisbruch vor dem Kürzen und den Zähler eines anderen Produkts. Die Antworten werden vorab berechnet; der vorhandene Schematransport und die nachgelagerte Prüfung binden sie unverändert. Die beiden exakt erkannten Aufgabenformen werden bei der Antwortbewertung zusätzlich unabhängig nachgerechnet; ein gleichwertiger Bruch mit einem anderen als dem ausdrücklich verlangten Nenner wird nicht als korrekte Darstellung gewertet. Quellenbeispiele und bereits gestellte Produkte werden ausgeschlossen. Fehlende oder widersprüchliche Regelbelege erzeugen keinen solchen Spezialplan. Andere Fächer, andere Formulierungen und Lernziele sind hierdurch nicht allgemein fachlich abgenommen.

Ein zweiter realer Lauf des wiederholbaren Opt-in-Tests vor dem Fix bestätigte die technische Kette erneut: vier bezahlte Aufträge, zwei gespeicherte Runden, 0,061151 USD und keine unbekannten Kosten. Ein dritter Lauf nach dem Fix ergab ebenfalls eine automatisch gespeicherte Folgeetappe mit den beiden vorgegebenen Aufgabenhandlungen; Kosten: 0,063226 USD, keine unbekannten Kosten. Der Test verwendet normale API-Einstiege, Scheduler-/Worker-Ticks und keine Folge-POSTs; er ist kein Ersatz für eine umfassende fachliche Prüfung der KI-Erklärungen und Tipps.

Die ursprüngliche fehlerhafte Folgeetappe wurde zusätzlich in einem sichtbaren Browser auf Desktopbreite geöffnet: Die erste Frage fragte nur nach dem Zähler von 7/12. Nach dem Fix war die neue pytest-Datenbank in diesem Lauf nicht sichtbar im Browser verfügbar. Daher werden keine 390-px-Abnahme des Folgeetappen-Fixes, Pushzustellung oder vollständige pädagogische Qualität behauptet. Der zugehörige opt-in Test ist `backend/tests/test_auto_followup_real_ai_optin.py`. Er ist standardmäßig deaktiviert, erzeugt ein festes künstliches Bild und benötigt eine isolierte Testdatenbank, eine temporäre Anbieterroute und einen ausschließlich außerhalb von Git gespeicherten Schlüssel. Er startet echte kostenpflichtige Provideraufrufe; keine automatischen Wiederholungen oder Fallbacks werden darin ausgelöst.

Die vollständige Tageshistorie wird für diese Spezialplanung lokal auf eine begrenzte Menge benutzter Zahlen verdichtet; selbst ältere Aufgaben außerhalb der 120 an das Modell übermittelten Fragen werden ausgeschlossen. Die interne Liste wird vor dem Anbieteraufruf entfernt. Bekannte Bruchschreibweisen einschließlich `\\frac`, `\\dfrac`, `\\tfrac` und beiden Produktreihenfolgen werden berücksichtigt; mehrdeutige Produktnotation führt vor der Anfrage zu einem nachvollziehbaren Stopp. Bei erschöpfter Zahlenauswahl wird keine alte Aufgabe wiederholt.

## Wiederholung nach der Historienkorrektur

Ein weiterer echter Lauf mit genau demselben künstlichen Foto erzeugte OCR, Gegenprüfung, Einstiegspaket und eine zusätzliche automatische Folgeetappe. Die Aufträge wurden normal reserviert; kein Folge-POST, kein künstlicher Versuch und keine Lernzeit wurden geschrieben. Die Testroute wurde aus aktuellen öffentlichen OpenRouter-Endpunktdaten, eigenen ZDR-Berechtigungsinformationen und einem ausdrücklich für den künstlichen Test gesetzten Kostenrahmen zusammengestellt. Sie ist **keine Kopie oder Abnahme der produktiven Route**. Die Endpunkte waren für beide Modelle `azure`; es gab keinen Anbieterwechsel nach Dispatch.

| Auftrag | Modell | Kosten USD | Kostenquelle |
| --- | --- | ---: | --- |
| OCR | `openai/gpt-6-luna` | 0,001160 | reported |
| OCR-Gegenprüfung | `openai/gpt-6.1-sol` | 0,016570 | reported |
| Paket | `openai/gpt-6.1-sol` | 0,045242 | reported |
| automatische Folgeetappe | `openai/gpt-6.1-sol` | 0,042906 | reported |
| Gesamt | | **0,105878** | |

Das künstliche Foto wurde in den für diesen Fall wesentlichen Regeln und Beispielen richtig übernommen. In der Folgeetappe waren zwei verschiedene Freitextaufgaben ohne Auswahloptionen gespeichert: `1/5 · 3` mit der verlangten ungekürzten Darstellung `3/5` und `3/5 · 4` mit dem gesuchten Zähler `12`. Beide Musterlösungen, die Hinweise und die ausführlichen Aufgabenerklärungen sind rechnerisch stimmig; die Hinweise nehmen die jeweilige Lösung nicht vorweg. Beide Lösungsgrafiken waren als `solution` gekennzeichnet und blieben in der serverseitigen Projektion selbst bei drei offenen Tipps verborgen. Eine echte Browser- oder Androidsichtprüfung dieses Laufs fand nicht statt.

Auffällig war der Einführungstext der Folgegrafik: Das Modell lieferte genau die erlaubten 350 Zeichen und brach nach einem öffnenden Anführungszeichen mitten im Satz ab. Der gespeicherte separate Einführungstext war fachlich passend und vollständig. Die Anzeigeprojektion verwendet für einen einzelnen Schritt nur dann die gespeicherte Erklärung, wenn sie vollständig endet und die Antworten der eng erkannten, serverseitig geplanten Bruchaufgaben darin nicht als Zahl, Bruch, gleichwertiger numerischer Bruch oder einfache ausgeschriebene Zahl vorkommen. Der Grafiksnapshot bleibt dabei unverändert. Wenn diese konservative Prüfung oder eine vollständige Erklärung fehlt, wird der Grafikstatus als unvollständig ausgegeben. Bei Aufgaben ist die Lösungserklärung weiterhin erst nach ausdrücklichem Aufdecken zugänglich. Die Prüfung beweist keine allgemeine semantische Nichtoffenlegung, und andere Arten unvollständiger Modelltexte sind nicht generell erkannt.

Ist der Ersatztext für diesen erkennbaren Abbruch nicht geeignet, liefert die Kinderansicht weder den abgebrochenen Schritt noch den ungeprüften Einleitungstext aus. Der bestehende Status `incomplete` signalisiert die fehlende Grafik; der gespeicherte Originaltext bleibt in der Elternansicht erhalten. Ein Flutter-Widgettest mit diesem Status und leerer Einführung bestätigt, dass „Weiter zu den Übungen“ die gespeicherte Aufgabe öffnet, ohne einen KI-Auftrag oder eine Antwort zu erzeugen. Das belegt den aktuellen getesteten Client, keine vollständige Abnahme aller älteren Clients.
