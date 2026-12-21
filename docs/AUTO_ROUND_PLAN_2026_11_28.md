# Priorität: Lernrunden aus Heftthemen vorbereiten

Betreiberauftrag vom 28.11.2026: Bereits beim Entstehen des Lernwegs nach
Heftverarbeitung sollen passende Lernrunden automatisch vorbereitet werden,
damit das Kind beim Öffnen nicht jedes Mal eine Erzeugung auslösen und warten
muss. Vorbereitung ist nicht gleich Start: kein Lernzeit- oder Antwortbeleg,
keine aktive Runde allein durch Erzeugung. Bereits gespeicherte Runden müssen
erreichbar bleiben. Abrufe/Seitenwechsel bleiben rein lesend.

Die normale Grenze von zwölf Etappenanforderungen pro zehn Minuten und
anfragendem Konto gilt weiterhin. Ist das Zeitfenster ausgeschöpft, wartet
der Hintergrundlauf ohne zusätzlichen Anbieteraufruf auf das nächste Fenster.
Nur ein ausdrücklich angeforderter erfolgreicher Wiederholungsversuch kann
einen zuvor gestoppten Lauf fortsetzen; ein Fehler wird nicht automatisch
erneut an den Anbieter gesendet.

## Beobachteter Iststand
- `learning.plan` bietet bestätigte Einzelmaterialien und nicht materialisierte
  `study_path`-Etappen als Startkandidaten; `library.learning_subjects` gruppiert
  diese mit bereits gespeicherten Einheiten. Das UI zeigt Material/Etappe als
  „Runde vorbereiten“; nur bestehende Einheiten starten sofort.
- `school_preparation` verwaltet Quelle, Session, Eltern-/Familienrechte,
  Providerrevision, Tarife, Folgejobs und atomare Reservierung. Die bestehende
  Paketpartitionierung kann Erstaufgaben bereitstellen; nur ungedeckte
  Lernwegblöcke brauchen weitere Vorbereitung.
- `study_path.prepare_block` erzwingt bislang eine bewusste Einzelanforderung,
  maximal einen laufenden Kinderauftrag und fachliche Reihenfolge. `job_context`
  prüft Quellenfingerprints, Plan und `block_reason` erneut. Diese Prüfungen
  dürfen für Hintergrundarbeit nicht still umgangen werden.

## Umsetzung / Nachweis offen

### Heftfoto bei geschlossenem Tab weiterverarbeiten · 20.12.2026

Zwei [Chrome-Fälle](../backend/tests/test_photo_local_browser.py) prüfen die
automatische Vorbereitung eines einzelnen künstlichen Mathefotos. Nach einer
Abgabe sieht das Kind den ausstehenden Auftrag auch in einem neuen Tab.
Anschließend schließt der Test alle Seiten des Browserkontexts. Erst jetzt
startet die reguläre Worker-Schleife. Sie beendet den ersten Abschreibauftrag
und hält an. Nach dem erneuten Aufruf des Worker-Einstiegs im selben
Testprozess folgt genau eine Gegenprüfung für diese gespeicherte Lesung.

- Bei zwei übereinstimmenden Lesungen ist nach der Rückkehr genau eine lokale
  Bruchrunde bereit. Nur „Einheit starten“ beginnt die Runde.
- Scheitert die Gegenprüfung, bleibt das Foto gespeichert. Sein freigegebener
  Lerntext ist leer. Das Kind sieht den Fehler auf der Seite und beim
  Schultag. Weder ein neuer Leseversuch noch eine Paketerzeugung, Runde
  oder Antwort entsteht.

Ein dritter Fall führt nach demselben Wiederanlauf bis zur Bearbeitung und
zum Wiederöffnen einer Antwort. Alle drei Fälle verwenden die lokale Flutter-
Webversion und simulierte Anbieterantworten. Gegenstand sind die gespeicherten
Übergänge zwischen zwei Aufträgen. Die Erkennungsqualität eines echten
Anbieters und weitere Fächer bleiben offen.

### Regulärer Neustart nach jedem Arbeitsschritt am 21.12.2026

Ein weiterer [Prozesstest](../backend/tests/test_photo_worker_process_restart.py)
schließt den API-Client direkt nach der einmaligen Abgabe. Drei getrennte
[Worker](../backend/tests/photo_process_worker.py) übernehmen nacheinander
die Abschrift, die Gegenprüfung und die lokale Bruchrunde. Jeder erhält
unmittelbar nach Übernahme seines Auftrags `SIGTERM`. Damit kann der
reguläre Signalhandler den begonnenen Schritt abschließen. Erst der nächste
Prozess übernimmt den folgenden Schritt aus der Datenbank.

Die beiden simulierten Lesungen prüfen jeweils dieselben gespeicherten
Bildbytes. Nach der ersten bleibt der Lerntext gesperrt. Nach der zweiten
ist die Quelle bestätigt, eine Runde gibt es zu diesem Zeitpunkt noch
nicht. Für die lokale Erstellung ist im Test die Option für gemischte
Zahlen eingeschaltet. Jeder Auftrag hat genau einen Versuch und eine
eigene Abrechnung. Die lokale Runde kostet null und ruft kein Modell auf.

Ein vierter Prozess findet in fünf Durchläufen keinen weiteren Auftrag.
Nach erneuter Kinderanmeldung und zwei Statusabrufen bleibt genau eine
unbegonnene Runde zur bestätigten Revision erhalten. Es gibt keine Antwort
und keine Lernzeit. Der Test bestand mit SQLite und PostgreSQL 16. Die
Lesungen liefern fest vorgegebene künstliche Texte. Ob ein echter Anbieter
das Bild richtig liest, bleibt offen.

### Abbruch während der ersten oder zweiten Lesung am 20.12.2026

Der [Prozesstest](../backend/tests/test_photo_worker_process_restart.py)
lädt über den Kinderzugang eine künstliche Seite hoch und gibt den Schultag
einmal ab. In einem Fall unterbricht er die erste Lesung, im anderen
die Gegenprüfung einer bereits gespeicherten Abschrift. Der Test sendet
`SIGKILL`, sobald der [separate Worker](../backend/tests/photo_process_worker.py)
die Bilddaten an die simulierte Anbieterfunktion übergeben hat.

Ein gerade gestarteter Auftrag bleibt bei der ersten Prüfung aktiv.
Anschließend setzt der Test ausschließlich dessen Startzeit um fünf Minuten
zurück. Ein neuer Prozess durchläuft die reguläre Worker-Schleife fünfmal.
Schon vor einem weiteren Clientzugriff ist die Abgabe als gespeichert markiert.
Der unterbrochene Auftrag hat genau einen Versuch und den Fehler
`interrupted`. Die Kosten bleiben unbekannt (`failed_unknown`), der volle
Betrag bleibt einmal reserviert. Bei der Gegenprüfung bleibt die erste
Lesung mit ihrer separaten Kostenbuchung erhalten.

Die Wiederholung derselben Abgabe, eine neue Kinderanmeldung und drei
Statusabrufe erzeugten keinen weiteren Auftrag. Das Foto war unverändert
abrufbar. Die Seite zeigte die fehlgeschlagene Prüfung und gab keinen
Lerntext frei. Es entstand keine neue Einheit. Die frühere Runde mit
Antwort und 17 Sekunden Lernzeit blieb unverändert. Beide Fälle bestanden
mit SQLite und einem isolierten PostgreSQL 16. Sie prüfen den API- und
Workerablauf. Es gab keinen externen Modellaufruf.

### Fehlgeschlagene Einzelheft-Runde in Chrome am 20.12.2026

Der [Browserfall](../backend/tests/test_notebook_local_browser.py)
`test_auto_notebook_failure_opens_source_without_retry_in_child_browser`
beginnt mit einer bestätigten künstlichen Mathematikseite ohne Schultag.
Er verwendet den regulären Planer und die Übernahme des Auftrags durch
den Worker in einer separaten SQLite-Datenbank. Die vier Ansichten öffnen
jeweils eine neue Kindersitzung.

1. Vor der Reservierung bleibt ein Antippen bei 390 Pixeln im Fach.
   Es gibt noch keinen Auftrag und keinen Verbrauchseintrag.
2. Der reservierte Auftrag öffnet bei 390 Pixeln die wartende Vorbereitung.
   Nach der Übernahme durch den Worker zeigt die Desktopansicht bei 1280
   Pixeln die laufende Vorbereitung desselben Auftrags.
3. Ein simulierter Anbieterabbruch hält die Vorbereitung an. Bei 390 Pixeln
   führt „Heftseite ansehen“ auch nach erneutem Laden zur ursprünglichen
   Seite. Alle drei Statusansichten bieten keinen Lernstart an.

Es blieb bei einer simulierten Anfrage. Die ursprüngliche Reservierung war
mit unbekannten Kosten vermerkt. Auch ein weiterer Durchlauf des Planers
legte keinen neuen Auftrag an. Die abgeschlossene ältere Runde behielt
ihre Antwort und 87 Sekunden Lernzeit. Der Test umfasst weder den
Fotoimport noch einen kostenpflichtigen Aufruf oder eine manuell gewählte
neue Übung.

### Nach der Abmeldung eine Fotoabgabe fortsetzen · 21.12.2026

Beim Abmelden endet die Berechtigung für die laufende Vorbereitung.
Wurde vorher ein Schritt gespeichert, bleibt sein Ergebnis erhalten.
In 1.38.196+351 fehlte nach erneuter Anmeldung in zwei Fällen der Weg
weiter. Vor der Gegenprüfung meldete die API keinen nächsten Schritt.
Vor der ersten Aufgabenrunde erkannte Flutter die Freigabe nicht.

Der [Test](../backend/tests/test_photo_logout_resume.py) verwendet ein
künstliches Mathefoto. Die Abgabe und das Abmelden erfolgen über die
Kinder-API. Der Worker hält an, bevor er den nächsten Auftrag reserviert.
In einem frischen [Chrome-Fenster](../qa/seven_day_browser.mjs) meldet sich
das Kind wieder an, öffnet denselben Schultag und lädt ihn neu. Bis hierhin
bleibt die Anmeldung der einzige Schreibzugriff des Browsers.

- Nach der ersten Lesung prüft die API, ob die gespeicherte Abschrift
  genau zu dieser Seite, ihrer Revision und dem Auftrag gehört. Bei
  automatischer Seitenprüfung berücksichtigt die Zugangskontrolle die
  Route für die Gegenprüfung. Bei 390 Pixeln geht es mit „Lesen fortsetzen“
  weiter.
- Nach der erfolgreichen Gegenprüfung führt „Erneut vorbereiten“ bei
  1280 Pixeln direkt zur Aufgabenplanung. Das Foto wird kein weiteres Mal
  gelesen.

Die alte Sitzung bleibt widerrufen. Erst ein ausdrückliches Absenden über
die neue Sitzung startet die Fortsetzung. Der API-Test prüft zusätzlich
gesperrten Zugang und einen wiederholten Auftrag mit demselben Schlüssel.
Pro Fall bleiben zwei simulierte Bildlesungen und ein lokaler Paketauftrag
mit jeweils einer Abrechnung. Die einzige Runde bleibt ungestartet, ohne
Antworten und ohne Lernzeit. Damit ist die Wiederaufnahme zwischen zwei
gespeicherten Schritten geprüft. Die Qualität echter Fotoerkennung und die
Wiederaufnahme während eines laufenden Anbieteraufrufs sind gesonderte Fragen.

Öffnen zwei Kindersitzungen denselben unterbrochenen Stand, bleibt der
erste ausdrücklich gestartete Auftrag an seine Sitzung gebunden. Die
zweite Sitzung kann ihn auch in der Lücke zwischen einem gespeicherten
Ergebnis und dem nächsten Arbeitsschritt nicht übernehmen. Trifft ihr
Tipp erst nach Fertigstellung ein, bleiben Status, Revision, Lernplan und
Auftragskennung unverändert. Eine andere Sitzung allein ändert die
Einstellung zur Seitenprüfung nicht. Der getrennte Fall einer echten
Umstellung von manueller auf automatische Prüfung bleibt ausdrücklich
[getestet](../backend/tests/test_material_auto_review.py).

#### Getrennter Android-Versuch

Auf dem Stand `57f5f191` liefen beide Unterbrechungen zusätzlich in der
[Android-Testapp](../app/qa/fraction_device_main.dart) 1.38.197+352.
Der Pixel-6-Emulator verwendete Android 15 (API 35), Google APIs x86_64
Revision 9, 1080 × 2400 Pixel bei 420 dpi, Google-Play-Dienste 24.23.35
und Gboard 14.2.09. Das Emulatorprogramm 37.2.13.0 und das Systemabbild
weichen von den [Projektversionen](../toolchain.json) 37.2.12 und 7 ab.
Die Debug-App lief im getrennten Paket `de.dorfspy.schulpilot.updateprobe`
über ADB-Portweiterleitung, lokales HTTPS mit Caddy 2.6.2 und eine
eigene SQLite-Testdatenbank je Durchlauf.

Nach „Status ansehen“ wurde die App vor dem Fortsetzen beendet und kalt
gestartet. Die Kindersitzung blieb gültig. Beim zweiten Öffnen war jeweils
derselbe Schritt sichtbar. Erst der Tipp auf „Lesen fortsetzen“ oder
„Erneut vorbereiten“ sendete einen Vorbereitungsauftrag. Der Lernweg
zeigte in beiden Fällen „0 von 2 Aufgaben bearbeitet“. Die Datenbank
bestätigte je eine ungestartete Runde, zwei simulierte Bildlesungen und
einen lokalen Paketauftrag. Die Prüfung mit zwei gleichzeitig angemeldeten
Geräten erfolgte separat über die API. Physische Hardware, echte KI und
eine Auslieferung über Google Play waren nicht Teil des Versuchs.

### Korrigierte Heftseite am 21.12.2026

Der [Browserfall](../backend/tests/test_photo_local_browser.py)
`test_browser_stale_source_waits_for_explicit_retry` beginnt mit der
Fotoauswahl, dem Zuschnitt und der Abgabe einer künstlichen Bruchseite
bei 390 Pixeln. Nach einer simulierten Lesung bestätigt ein Elternkonto
über die API die Seite. Das Kind fordert eine Runde an. Noch vor der
Verarbeitung korrigiert das Elternkonto die Überschrift. Die
Rechenbeispiele bleiben unverändert.

Der erste Paketauftrag scheitert an der überholten Revision. Keine Runde
entsteht. Beim erneuten Öffnen sieht das Kind den Grund. Erst „Mit den
aktuellen Seiten neu vorbereiten“ stellt genau einen weiteren Auftrag
in die Warteschlange. Der Worker verarbeitet ihn mit aktivierter lokaler
Bruchplanung. Vor dem bewussten Start gibt es weder Lernzeit noch eine
gestartete Runde.

Nach der ersten selbstständigen Antwort schließt der Test den Tab.
Ein neuer Tab derselben Kindersitzung bei 1280 Pixeln zeigt „Richtig!“
und „Weiter“. Die Kennung der ungelesenen Rückmeldung entspricht dem
einzigen gespeicherten Versuch. Der Tagesplan enthält eine Runde, die
einzige Quellenbindung verweist auf die korrigierte Fassung. Der Beleg
des fehlgeschlagenen Auftrags bleibt unverändert, das lokale Paket
verbraucht keine Modell-Tokens. Echte Texterkennung und Änderungen der
fachlichen Beispiele sind in diesem Fall nicht geprüft.

### Weitere Nachweise und Grenzen

Zwischenstand: Für neue abgeschlossene Schultag-Vorbereitungen ist ein
quellen- und sitzungsgebundener Hintergrundlauf implementiert. Er reserviert
jeweils genau einen bestehenden Etappenauftrag, hält bei einem Fehlschlag an
und erzeugt weder Antworten noch Lernzeit. Die bisherigen Lernweg- und
Vorbereitungstests liefen mit 64 bestandenen und einem übersprungenen Fall;
gezielte künstliche PostgreSQL-Tests decken zusätzlich die automatische
Verarbeitung ab. Für neu bestätigte einzelne Heftseiten ohne Schultag gibt es
ebenfalls einen revisions- und sitzungsgebundenen Hintergrundauftrag. Dabei
wurden 14 künstliche PostgreSQL-Fälle einschließlich paralleler Worker sowie
Export, Löschung und Aufbewahrung geprüft. Beide Warteschlangen durchlaufen
auch bei mehr als 100 wartenden Einträgen alle Seiten in begrenzten Portionen.
Ein ausgeschöpftes kurzes Anfragelimit verzögert die Reservierung bis zum
nächsten Fenster; Kosten- und Kontingentsperren bleiben davon getrennt und
stoppen den Auftrag. Ein fehlgeschlagener Anbieterauftrag wird nicht dadurch
wiederholt.
Exakt gleiche normalisierte Fotos desselben Kindes und Schultags werden bei
Upload mit Schlüssel nun als eine Seite gespeichert, auch wenn die Schlüssel
verschieden sind; alle akzeptierten Schlüssel bleiben wiederholbar. Der
Fotoverlauf benennt die bereits gespeicherte Seite. Unterschiedliche Fotos,
andere Tage und andere Bereiche bleiben getrennt. Ältere Uploads ohne Schlüssel
behalten ihren ausdrücklichen Duplikathinweis; eine allgemeine Erkennung nur
ähnlicher Fotos findet nicht statt. Ein isolierter künstlicher Mathematikfall
erzeugte inzwischen mit echten KI-Aufrufen eine Einstiegsrunde und eine
zusätzliche Folgeetappe; ein weiterer echter künstlicher Biologiefall scheiterte
an der fachlichen Grafikprüfung und wird untersucht. Einzelheiten und Grenzen
des Mathematikfalls stehen im [Testbericht](AUTO_FOLLOWUP_ISOLATED_EVIDENCE_2026_11_28.md).
Bei der besonderen Planung von Bruch-mal-Ganzzahl-Aufgaben werden gemischte,
negative oder dezimale Produkte im Aufgabenverlauf nicht mehr als scheinbar
einfache Produkte eingelesen: Für diese nicht unterstützten Schreibweisen wird
die Planung vor dem Anbieteraufruf vorsichtig angehalten. Der Test verwendet
synthetische Beispiele; eine allgemeine Erkennung solcher Rechnungen oder ein
realer Vorfall ist damit nicht belegt.
Auch Produkte mit Dezimalzahlen im Nenner, in Bruchschreibweise oder LaTeX,
werden dabei nicht als ganzzahlige Nenner abgeschnitten oder übersehen; Punkt
und Komma ohne anschließende Ziffer bleiben normale Satzzeichen.
Ein künstlicher Altaufgaben-Test deckt außerdem einen widersprüchlichen Tipp
bei einer unabhängig überprüften Bruchprodukt-Auswahlaufgabe ab: Eine längere
Anweisung, Zähler und Nenner zu multiplizieren, wird nicht mehr zusammen mit
dem korrekten Zwischenprodukt angezeigt. Das Kind erhält stattdessen einen
kurzen Verweis auf die Erklärung. Bereits gespeicherte Hinweise und Antworten
bleiben erhalten; die angezeigte Hilfe zählt weiterhin als Unterstützung.
Dasselbe gilt für eindeutig falsche Faktoren in längeren Hinweisen mit
anschließendem Kürzungsschritt; korrekte solche Hinweise bleiben unverändert.
Bei einer erkannten Nenneraddition unterscheidet die Lernbegleitung nun
gleiche und ungleiche Nenner: Bereits gleichnamige Brüche müssen nicht erst
erweitert werden; bei ungleichen Nennern empfiehlt der Tipp das Erweitern nur
dort, wo es nötig ist. Die Hinweise verraten das Endergebnis nicht.
Die gezielte Nenner-Rückmeldung setzt nun eine als Ganzes erkannte einfache
Bruchaddition voraus. Ist nur eine Teilsumme innerhalb einer zusammengesetzten
Rechnung erkennbar, wird sie weder als gesamte Aufgabe bewertet noch ein
passender Additionstipp behauptet; die Bewertung bleibt offen. Ein künstlicher
API-Ablauf prüft außerdem erhaltene Hilfemarkierung und gespeicherte Antwort.
Nicht vollständig erkannte Formulierungen können dadurch ebenfalls offen
bleiben; ein allgemeiner Rechner für zusammengesetzte Terme ist das nicht.
Eine vollständige fach- und geräteübergreifende Browserprüfung steht weiter aus.
Die bei automatischen
Etappen beobachtete Lernstandsänderung ist noch nicht atomar vollständig
abgesichert; siehe [Evidenzbeobachtung](AUTOMATIC_EVIDENCE_OBSERVATION.md).
Deshalb bleibt der übergeordnete Punkt offen.

Ein künstlicher End-to-End-Test deckt inzwischen Upload, zwei Erkennungen und
eine vorbereitete Runde ab; ein zweiter prüft parallele Uploadwiederholungen
mit demselben Schlüssel. Ein weiterer Test prüft die private In-App-Meldung
mit der passenden Rundenroute, wiederholten Recovery-Läufen, Zugriffstrennung
und Quellenänderung auf SQLite und PostgreSQL. Dabei findet kein Anbieter- oder
Push-Aufruf statt; eine tatsächliche Firebase-Zustellung ist damit nicht
nachgewiesen.
Dieselben Eigenschaften wurden auch für automatisch vorbereitete einzelne
Heftseiten geprüft, einschließlich paralleler Recovery-Läufe und
Quellenänderungen vor und nach dem Bereitstellen der In-App-Meldung.
Ein künstlicher Anbietergrenzfall deckt zudem Quellenrevisionen vor und
während eines Einzelrundenauftrags ab: Die Ausgabe wird verworfen, Kosten
werden entsprechend dem Versandzustand geführt und bestehende Antworten
bleiben erhalten. Ein automatischer Retry findet dabei nicht statt.
Ein weiterer synthetischer Test widerruft Kindersitzung beziehungsweise
Eltern-Familienmitgliedschaft vor und während des Aufrufs und prüft dasselbe
Erhaltungs- und Abrechnungsverhalten auf SQLite und PostgreSQL. Das ist keine
Prüfung des Push-Opt-ins oder einer Gerätezustellung.
Ein weiterer künstlicher Wiederaufnahmefall deckt das bewusste Löschen einer
gerade vorbereiteten Runde ab: War der Hintergrundzähler noch nicht oder
bereits darüber hinausgeschaltet, wird ausschließlich der gelöschte Block
aus einer unveränderten laufenden Warteschlange entfernt und die Position
angepasst. Die Runde wird dabei nicht erneut erzeugt; die übrigen Blöcke können
weiterlaufen. Veraltete Quellen, geänderte Planung, blockierte Läufe und
Löschjournal-Wiederholungen werden nicht wieder aktiviert. Läuft bereits ein
anderer Auftrag, bleibt die Löschung durch die bestehende Sperre untersagt.
Beim Abschluss eines automatischen Einzelheft-Auftrags prüft der Scheduler
zusätzlich, ob das Ergebnis tatsächlich eine gespeicherte Runde desselben
Kindes mit genau der bestätigten Quellrevision enthält. Fehlende, fremde oder
widersprüchliche Ergebnisse, eine falsche Auftragsart, unbekannte Zustände
oder widersprüchliche Absender-/Auftragskennungen bleiben blockiert. Ein
als inkonsistent erkannter laufender oder abgeschlossener Auftrag wird auch
vor dem Schedulerlauf nicht als nutzbarer Link angezeigt; ein fehlgeschlagener
Auftrag mit passender Herkunft behält seinen regulären Weg zur
bewussten Wiederaufnahme. Der Scheduler erzeugt keinen erneuten
Anbieterauftrag. Bestehende Runden, Antworten und Kostenbelege bleiben erhalten.
Dies ist eine Prüfung
der Ergebnisbindung mit künstlichen Daten, kein Nachweis der allgemeinen
Fehlerfreiheit der Hintergrundvorbereitung.
Die Anzeige vergleicht auch bei einem bereits abgeschlossenen
Vorbereitungsauftrag, ob die gespeicherte Runde geöffnet werden kann.
Zurückstellungen, spätere Termine, unpassende Rundenarten und erkannte
Altinhalte mit Fehlern entfernen den irreführenden Auftragslink; die
Heftseite bleibt erreichbar. Der gespeicherte Auftrag und seine
Ergebnisse werden dadurch nicht umgeschrieben. Wenn eine bestehende
Runde wieder verfügbar wird, dient weiterhin derselbe Auftrag als
Verweis. Lesezugriffe senden keine zusätzliche KI-Anfrage. Der
gebündelte Abgleich benötigt bei bereits ermittelten blockierten Runden
für 35 Heftseiten höchstens zwei Abfragen.

Ein lokaler Chrome-Test mit künstlichen Heftseiten und echter API prüft
denselben abgeschlossenen Auftrag vor und nach der Fälligkeit. Zunächst
öffnet der Eintrag „Vorbereitung angehalten“ nur die Heftseite; sobald
die gespeicherte Runde fällig ist, öffnet „Runde ist bereit“ den
ursprünglichen Auftrag. Die Navigation führt keinen neuen Auftrag aus
und erzeugt keine Reservierung oder Antwort. Der Browser-Prüflauf verlangt
diesen konkreten Testnachweis. Das ist keine Abnahme des vollständigen
Hintergrundlaufs, echter KI oder physischer Geräte.

Ein bereits gespeicherter Vorbereitungslink in der Kinderansicht prüft
den aktuellen Stand ebenfalls erneut. Bei einer zurückgestellten Runde
zeigt er keinen Startknopf. Die bestätigte, unveränderte Heftseite lässt
sich weiterhin öffnen; bei geänderter Quellrevision wird kein Heftseiten-
Link aus dem alten Auftrag angeboten. Ein Neuladen erzeugt keinen neuen
Auftrag und kann denselben Auftrag nach Fälligkeit wieder öffnen.

Die Bereit-Meldung prüft die Fälligkeit der Runde und eines verknüpften
Elternauftrags ebenfalls im lokalen Kalendertag des Kindes. Vor Fälligkeit
wird keine neue Meldung angelegt und eine vorhandene wird ausgeblendet.
Wird dieselbe Runde wieder fällig, bleibt der Verweis im noch gültigen
Meldezeitraum derselbe. Damit ist keine Gerätezustellung nachgewiesen.
Die Listenabfrage prüft Herkunft und mehrfach verknüpfte Intents gebündelt,
ohne für jede Seite eine weitere Datenbankabfrage auszuführen. Bei gleichzeitig
ändernden Aufträgen oder Quellen sind Listenabfrage und die anschließende
Quellabfrage keine serialisierte Momentaufnahme; bestehende Prüfungen vor
Ausführung und Veröffentlichung gelten unverändert weiter.
Weitere synthetische PostgreSQL-Renntests prüfen beide Reihenfolgen zwischen
Worker-Veröffentlichung und Wiederherstellung eines unterbrochenen Auftrags:
Ein verspätetes Ergebnis wird zurückgerollt; bei zuerst abgeschlossener
Veröffentlichung entsteht genau eine In-App-Meldung. Wiederholte Recovery
startet keinen neuen Anbieteraufruf, und unbekannte Kosten bleiben reserviert.
Dies belegt weder tatsächliche Push-Zustellung noch allgemeine Deadlockfreiheit.
Im Lernbereich zeigt eine bestätigte einzelne Heftseite jetzt die laufende,
wartende oder angehaltene automatische Vorbereitung statt eines erneuten
Startknopfs. Ein vorhandener Job wird nur nach Kind-, Familien- und aktueller
Quellrevisionsprüfung verlinkt; die Anzeige startet keine KI. Nach Fehlern
führt der Status bei unveränderter Quelle zur Heftseite, wo eine spätere
Übung ausdrücklich regulär ausgewählt werden kann. Ein einfacher Material-
POST aus einer veralteten Ansicht wird während des automatischen Wartens oder
Laufens unter Child-Sperre vor der Reservierung abgewiesen; Elternaufträge
und ausdrückliche Heftauswahlen bleiben separat. Bisherige Antworten und
Runden bleiben erhalten. Fertige Job-Quellen werden je höchstens 500 Seiten
gebündelt geprüft; ein Test mit 35 Einträgen benötigt zwei SELECT-Abfragen.
Ist dieselbe aktuelle Seite bereits als Nebenquelle einer gespeicherten
aktiven, pausierten oder noch nicht begonnenen Runde enthalten, führt der
Status direkt zu dieser Runde statt eine weitere Vorbereitung anzubieten;
eine bereits aktive oder pausierte Runde hat dabei Vorrang vor einer neueren,
unbegonnenen Runde.
Fremde Kinder, andere Quellenrevisionen, zukünftige Termine, zurückgestellte
Runden, Vokabelrunden und bekannte fehlerhafte Altinhalte bleiben ausgeschlossen. Wiederholte Scheduler- und Listenaufrufe
erzeugen keine Aufträge, Kosten oder neuen Lernnachweise; vorhandene Antworten
bleiben unverändert. Künstliche Tests prüfen diese Fälle auf SQLite und PostgreSQL.
Bei einer mit einem Elternauftrag verknüpften Runde gilt für den Direktverweis
zusätzlich dessen tatsächliches `scheduled_for` im Kalender des Kindes. Ein
zukünftiger Termin oder ein Auftrag eines anderen Kindes wird nicht als
startbereit angezeigt; ein Auftrag ohne Starttermin oder mit heutigem Termin
bleibt zugänglich. Eine andere bereits fällige Runde kann weiterhin als
Direktverweis angeboten werden.
Der Test deckt auch wiederholte Statusabrufe und den Erhalt früherer Antworten
ab. Die Anzeige startet keine Vorbereitung und verschiebt keinen Elternauftrag.
Die vollständige Browser- und Echtanbieterabnahme
steht weiterhin aus.
1. Trigger ausschließlich an einer gespeicherten bestätigten Heft-/Lernweg-
   Revision, nicht bei GET, und ein dauerhaftes revisionsgebundenes Journal:
   Block- und Quell-IDs, Reihenfolge, Zustand, Ursprungssitzung und -familie,
   Provider-/Elternplanrevision sowie idempotente Auftragskennung.
2. Fehlende Themenrunden mit bestehenden vorbereiteten Einheiten abgleichen;
   Atomik für parallele Uploads, erneute Verarbeitung, mehrere Geräte und
   Überschneidungen. Pro Kind/Quelle/Block kein Duplikat und niemals
   beantwortete oder laufende Einheiten überschreiben.
3. Serverseitiger Worker nimmt zulässige offene Blöcke begrenzt nacheinander
   auf; normale Budgetreservierung, Kostenbuchung, Berechtigung, Consent und
   Providerbindung vor/nach jedem Aufruf. Kein automatischer Providerwechsel,
   kein endloses Retry; Fehler und Kosten nachvollziehbar, Status sichtbar.
4. Vorberechnung darf fachliche Anpassung an spätere Antworten nicht als
   bereits erfolgt ausgeben. Reihenfolge/Elternpflichten wahren; bei geänderter
   Quellen-, Plan- oder Lernstandsbasis veraltete noch nicht begonnene
   Vorbereitungen als solche kennzeichnen und bewusst neu einordnen, bestehende
   Antworten niemals umschreiben. Keine Vorhersage von Beherrschung.
5. Kind sieht einsatzbereite Runde direkt und beim Fehler eine verständliche
   Wiederaufnahme; offene Lernrunde und Zwischenstände bleiben bedienbar.
   Eltern erhalten verständlichen Status. Benachrichtigung nur bestehende
   Berechtigungen/Ruhezeiten, keinerlei privaten Inhalte in Push.
6. Künstliche SQLite-/PostgreSQL-Tests für Revisionen, Sperren, parallele
   Events, Budget/Session-/Freigabeentzug, Workerabbruch, Fehler und bestehende
   Runden; echter autorisierter KI-Test mit künstlichen Daten und Browserprüfung.
   Nicht als erledigt markieren, bevor das tatsächlich nachgewiesen ist.
