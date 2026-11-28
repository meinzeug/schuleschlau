# Unbeschriftete Zeichnung: isolierter Erkennungstest

Die künstlich erzeugte Referenz `05_unbeschriftetes_diagramm.png` zeigt vier
schraffierte Rechtecke unterschiedlicher Höhe und zwei Linien mit Pfeilspitzen.
Sichtbare Beschriftungen, Werte und Einheiten fehlen. Die Bedeutung und das
Fach sind daraus nicht belegt. Die Referenz wurde von der Coding-AI
sichtgeprüft; eine unabhängige fachliche Abnahme fand nicht statt.

Das bisherige Ausgabeschema verlangte für jeden lesbaren oder teilweise
lesbaren Inhalt ein nichtleeres Fach, Thema und eine wörtliche Abschrift.
Eine genauere Antwort mit separatem Bildbefund und leerer Abschrift scheiterte
deshalb im isolierten Regressionstest. Sie hätte nur als unleserlich oder mit
erfundenen Angaben durch das Schema gepasst.

Ein eng begrenzter Sonderfall erlaubt nun `partial` mit leerer Abschrift,
leeren Fach- und Themenfeldern, mindestens einem vorläufigen Bildbefund und
einem ausdrücklichen Unsicherheitshinweis. Textblöcke und Hausaufgaben müssen
leer sein; `readable`, eine behauptete Fach-/Themenzuordnung oder ein Befund
ohne Unsicherheit erfüllen diesen Sonderfall nicht. Der Befund wird weiterhin
getrennt gespeichert und bleibt auch nach dem Fotoabgleich keine Lernquelle.
Synthetische Tages- und Gegenprüfungstests prüfen, dass daraus keine Lernrunde
oder erfundener Text entsteht. Nach ausdrücklicher Elternbestätigung eines
Bildbefunds wurde zusätzlich geprüft, dass Lernquellenprojektion, Heftauswahl,
Tutor-Quellen und Grafikreferenzsuche ihn nicht als Textgrundlage übernehmen.

Am 28.11.2026 lief genau **ein** regulär reservierter OCR-Auftrag mit dem
SHA-256-fixierten künstlichen Bild in einer isolierten lokalen Testdatenbank.
Der ausdrücklich ausgewählte OpenRouter-Endpunkt war `openai/gpt-6-luna` über
`azure`; die [öffentlichen Endpunktmetadaten](https://openrouter.ai/api/v1/models/openai/gpt-6-luna/endpoints)
wurden zuvor auf Bild- und Schemaunterstützung sowie Preisgrenzen geprüft.
Datensammlungssperre und ZDR waren angefordert, Fallback war ausgeschaltet.
Es wurden weder Serverkonfiguration noch echte Kinderdaten kopiert. Laut
dem regulären Verbrauchsbeleg kostete dieser einzelne Aufruf 505 Mikro-USD
(0,000505 USD). Es gab keinen automatischen Folge- oder Wiederholungsaufruf.

Die KI meldete vier unterschiedlich hohe schraffierte Rechtecke an zwei
Pfeillinien als vorläufige Beobachtung. Abschrift, Fach und Thema waren leer;
`partial` und ein Hinweis auf unbekannte Bedeutung blieben erhalten. Das
Ergebnis wurde von der Coding-AI mit dem künstlichen Bild verglichen. Ein
einzelner Aufruf belegt weder allgemeine Erkennungsqualität noch eine
vollständige Gegenprüfung; die breite Abnahme auf unterschiedlichen Fotos,
Fächern und Endgeräten bleibt offen.
