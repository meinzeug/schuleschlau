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
die Fachzahl umgestellt.

Neue ausdrücklich angeforderte Anschlussübungen speichern unter der
Kindersperre einen versionierten Plan: stabile Fach-ID, Elternrevision,
gewünschte und tatsächliche Anzahl, geordnete Lernziel-IDs und die bereits
gebundenen Quellenrevisionen. Vor dem KI-Aufruf und erneut vor dem Speichern
wird die Bindung geprüft. Wurde zum Beispiel eine Elterneinstellung geändert
und anschließend zurückgesetzt, macht die neue Revision den ursprünglichen
Auftrag trotzdem ungültig. Eine vorab erkannte Abweichung verursacht keinen
Anbieteraufruf. Bei einer Abweichung während des Aufrufs bleibt der Rückblick
erhalten; das Ergebnis wird verworfen und ein bereits erfolgter Aufruf regulär
abgerechnet. Es gibt keinen automatischen Wiederholungsversuch. Idempotente
Wiederholungen binden den alten Schlüssel nicht neu; bestehende Jobs ohne
Versionsfeld bleiben verarbeitbar. Der interne Plan wird nicht an den Anbieter
oder an Clients übermittelt.

Das schützt den bisherigen Zweierpfad, schaltet aber noch keine längeren
Anschlussrunden frei. Dafür müssen die jeweiligen Fachplaner drei bis fünf
eigenständige, belegte Aufgabenkerne liefern und die exakten Aufgaben-/Ziel-
Paare auch bei der Ausgabe und beim Speichern prüfen.

Die Fotosynthese-Folgerunde besitzt außerdem einen isoliert geprüften
Planer für drei bis fünf Aufgaben nach dem bekannten Einstieg. Er verlangt
dieselbe bestätigte Seitenrevision und eine wörtlich belegte, eigenständige
Aussage je Aufgabe. Andere Seiten oder wiederholte Aussagen füllen fehlende
Belege nicht auf. Erneutes Prüfen des Plans erkennt unter anderem eine andere
Seite, veränderten Seiteninhalt, eine geänderte Grafikreferenz und umsortierte
Aufgaben. Die lokale Ausgabe verwendet nur feste Tipps und die wörtliche
Quelle als Rückmeldung. Künstlich gespeicherte Runden wurden über die
Kinder-API geöffnet und beantwortet: Vor dem Antwortversuch ist keine Option
als richtig markiert. Nach einer richtigen Antwort erscheint die Rückmeldung.
In einer isolierten Installation kann `EXTENDED_BIOLOGY_STUDY_ENABLED=true`
zusätzlich den regulären manuellen Lernreise-Start für diese eng geprüfte
Fotosynthese-Etappe freigeben. Die Einstellung ist standardmäßig aus.
Bei der Abnahme mit künstlichen Heftseiten übernahm der normale Plan die
elterliche Vorgabe von drei, vier oder fünf Aufgaben; der Worker speicherte
die lokal erstellte Runde mit ihren Grafiken, ohne einen KI-Anbieter
aufzurufen. Die gewöhnlichen Freigabe-, Quoten- und Budgetprüfungen bleiben
bestehen. Wird währenddessen die Quelle, der bisherige Aufgabenverlauf
oder die Anmeldung geändert, bleibt der bisherige Lernstand erhalten und
die neue Etappe wird verworfen. Zweierpfad und nicht passende Quellen
laufen unverändert. Für die automatische Vorbereitung gibt es getrennt
`EXTENDED_BIOLOGY_AUTO_STUDY_ENABLED=true` (standardmäßig aus). Diese
eng begrenzte Alternative zum Anbieteraufruf greift nur nach der
abgeschlossenen Vorrunde mit zwei belegten richtigen aktuellen Antworten.
Eine noch unbeantwortete Vorrunde, eine spätere falsche Antwort oder ein
unklarer Verlauf qualifizieren nicht. Änderungen zwischen Planung und
Speicherung verwerfen den lokal vorbereiteten Auftrag ohne neue Kosten.
Das automatische Vorbereiten startet die Runde nicht und speichert
keine Antwort. Für manuell und automatisch vorbereitete Runden wurde bei
390 Pixeln im Browser geprüft, dass ein Fehlversuch nach dem Wiederöffnen noch sichtbar ist,
zwei verschiedene Tipps abrufbar sind und eine richtige Wiederholung mit
Hilfe von einer unabhängigen Folgeantwort unterschieden wird. Transfer
auf eine neue Aufgabe zum selben Teilthema und Fachfreigabe bleiben offen.

Für den einfachen Stromkreis kann in einer isolierten Installation
`EXTENDED_PHYSICS_STUDY_ENABLED=true` einen eng geprüften manuellen Start
erlauben. Standardmäßig bleibt die Option aus. Die künstliche Vorrunde
enthält genau die beiden vorgesehenen Einstiegsfragen und ist an dieselbe
Heftseite gebunden. Der reguläre Start übernimmt händisch die ausgewählte
Etappe mit drei bis fünf Aufgaben und Speichern der geprüften Schaubilder,
ohne einen Anbieter aufzurufen. Neue Einstiegsrunden werden nicht durch
diese Option erzeugt. Ohne weitere Option bleibt die automatische
Vorbereitung unverändert. In einer isolierten Installation kann die
separate, standardmäßig ausgeschaltete Option
`EXTENDED_PHYSICS_AUTO_STUDY_ENABLED=true` nach dem bestätigten lokalen
Stromkreis-Einstieg genau eine passende Lerneinheit mit drei bis fünf
Aufgaben vorbereiten. Beide Einstiegsfragen müssen bereits richtig gelöst
sein. Die Einheit bleibt ungestartet, bereits manuell vorbereitete Arbeit
bleibt erhalten. Fehlende, geänderte oder widerrufene Belege dürfen weder
eine neue Runde noch einen Ersatzaufruf beim KI-Anbieter auslösen.

Für den Spezialfall „unechte Brüche in gemischte Zahlen umwandeln“ ist die
lokale Planung vorbereitet: Eine bestätigte Quelle muss das Verfahren
„Zähler durch Nenner“ mit einem rechnerisch passenden Beispiel belegen.
Dann kann der Planer drei bis fünf verschiedene Aufgabenkerne in der
vorgegebenen Lernzielreihenfolge bilden. Gleichwertige Brüche zählen als
derselbe Wert; zweifelhafter Verlauf oder zu wenig belegte Werte ergeben
kein erweitertes Angebot. Bei bloßen Beispielen bleibt der bisherige
Zweierplan nutzbar, soweit zwei neue Werte vorliegen. Die neue Planung
ist standardmäßig ausgeschaltet. Unter der internen Testeinstellung
`EXTENDED_FRACTION_PRACTICE_ENABLED=true` bindet die ausdrückliche
Kinderanforderung den längeren Plan nur, wenn der konkret reservierte
Anbieter OpenRouter ist und die Quelle genügend belegte Werte hat. Sonst
bleibt der Zweierpfad bestehen. Der separate Ausgabevertrag bindet Länge,
Aufgabenreihenfolge und geprüfte Grafiken; bei veralteten Quellen läuft kein
Anbieteraufruf. Beim schmalen Anbieterformat kommen nur Einführung,
Hinweise und Erklärtexte vom Modell zurück. Fragen, Antworten, Reihenfolge
und Grafiken stammen unverändert aus dem verifizierten Serverplan.
Doppelte JSON-Schlüssel und zusätzliche Felder werden nicht übernommen;
Einführung und Tipps dürfen keine Ziffern enthalten. Der Speicherweg prüft
den aktuellen Lernverlauf, die Quelle
und alle Grafiken nochmals gegen den festen Plan. Künstliche Backendtests
prüfen drei, vier und fünf Aufgaben über Kinder-API, Worker, Speicherung
und erneutes Öffnen, einschließlich unveränderter vorheriger Antworten.
Die geprüfte Aufgabenreihenfolge und die serverseitigen Lösungspaare
bleiben beim Speichern erhalten; beim erneuten Öffnen werden die Lösungen
nicht an Kinder ausgeliefert. Weitere Fälle prüfen fehlende, doppelte
oder veraltete Aufgaben. Die Flutter-Kinderansicht
wurde separat mit fünf gespeicherten Testaufgaben und erneutem Öffnen nach
Aufgabe zwei geprüft. Eine Live-Freigabe oder allgemeine Freigabe für
andere Fächer ergibt sich daraus nicht.

**Isolierte Anbieterprobe am 06.12.2026:** Auf Basis von `264b9e70`
erzeugte ein einziger Aufruf über OpenRouter (`openai/gpt-6.1-sol`,
fest an den geprüften Endpunkt gebunden) fünf Aufgaben aus der
festen künstlichen Bruchquelle. Die Runde wurde in einer frischen
SQLite-Testdatenbank gespeichert und als Kind wieder geöffnet;
die ursprüngliche Runde blieb erhalten und Lösungen blieben verborgen.
Der Test verbuchte 0,004174 USD bei 0,10 USD Reservierung. Vor der
Verkleinerung der Anfrage hatte dieselbe Grenze den Aufruf vor
Versand mit null Kosten gestoppt. Es wurden weder echte Kinderinhalte
noch die produktive Lerndatenbank für den Test verwendet. Kein
Live-Deployment; Freigabe und breitere Abnahme bleiben offen.

Vor dem Öffnen einer fertigen Anschlussrunde zeigt die Kindersicht die
tatsächliche Aufgabenanzahl. Eine bewusst auf zwei Aufgaben begrenzte Runde
wird entsprechend benannt; sie wird nicht als längere Runde angekündigt.
Der Server gibt die Zahl für einen abgeschlossenen Auftrag nur aus, wenn
dessen Ergebnis auf die gespeicherte Anschlussrunde desselben Kindes
verweist und deren Aufgabenzahl übereinstimmt. Alte oder widersprüchliche
Belege führen zu keiner Platzhalterzahl. Bei älteren Serverständen ohne
explizit bestätigte Zahl bleibt die Runde ohne Zahl erreichbar. Die Anzeige selbst startet weder
die Runde noch einen Anbieterauftrag. Künstliche Tests prüfen auch das
Wiederöffnen nach zwei Antworten und den Abschluss für drei, vier und fünf
Aufgaben; eine neue Live-Freigabe ist damit nicht verbunden.

Bei unbekannter Fachidentität bleibt die bisherige Automatik erhalten. Es gibt
keinen Nachweis für jede Anzahl und jeden Fachplaner. Die [isolierte
Anbieterprobe](SUBJECT_ROUND_COUNTS_PROVIDER_PROBE.md)
belegt den Mathe-Einstieg mit fünf Aufgaben sowie zwei Biologierunden mit
je zwei Aufgaben. Der Mathe-Testlauf endete wegen der nicht vorhandenen
Folgeetappe formal mit einem Fehler. Andere Fächer, Grafiken und Geräte
sind damit nicht abgenommen. Die optionalen Tests unter
`test_subject_counts_real_ai_optin.py` laufen nicht ohne ausdrücklichen Opt-in,
nur mit fest definiertem künstlichem Material und isolierter Testdatenbank.

### Zwei Heftseiten zum Erweitern von Brüchen

Am 21.12.2026 prüfte Codex auf dem Produktstand von `f9987e38` den
[Weg von zwei bestätigten Seiten zur Folgeetappe](../backend/tests/test_math_automatic_counts.py).
Beide künstlichen Seiten belegen dieselbe Rechenregel an verschiedenen
Beispielen. Damit reicht der Stoff nach der normalen Planung für einen
gemeinsamen Einstieg und eine weitere Etappe. Im früheren Versuch mit
einer kurzen Seite war nur der Einstieg vorgesehen.

Für jede Vorgabe von zwei bis fünf Aufgaben speicherte das Elternkonto
die Fachzahl einmal über die API. Das Kind gab die Seiten zusammen ab.
Der Worker rief die beiden regulären Adapter mit simulierten HTTP-Antworten
auf. Je ein Auftrag und ein Verbrauchsbeleg gehörten zum Paket und zur
Folgeetappe. Die Folgeetappe enthielt neue Kombinationen aus Zähler,
Nenner und Faktor. Beide Runden verwiesen auf die passenden Seitenrevisionen.
Vor dem Start gab es keine Antwort und keine Lernzeit.

Nach einer richtigen Antwort im Einstieg zeigte eine neue Kindersitzung
dieselbe Rückmeldung und genau eine bearbeitete Aufgabe. Die Folgeetappe
blieb ungestartet. Ihr Hinweis auf die zwischenzeitliche Übung war gesetzt.
Das Öffnen erzeugte keine weiteren Aufträge.

Zwei weitere Fälle verlangten fünf Aufgaben. Einmal lieferte die Simulation
nur vier. Ein anderes Mal verdoppelte sie Zähler und Nenner der geforderten
Lösung. Der Wert blieb gleich, die verlangte Erweiterung war falsch.
Beide Antworten wurden verworfen. Der Einstieg blieb erhalten und der
fehlgeschlagene Auftrag jeweils einmal abgerechnet. Auch weitere
Worker-Durchläufe erzeugten keine Ersatzrunde.

Die Prüfung beginnt mit gespeicherten Abschriften und endet an der API.
Fotoerkennung, tatsächliche Anbieterleistung und Gerätebedienung sind
gesondert nachzuweisen.

### Vom Foto zur zweiten Mathe-Runde in Flutter Web

Im [Browsertest](../backend/tests/test_math_photo_browser.py) am
21.12.2026 wählte das Elternkonto bei 390 Pixeln vier Aufgaben für
Mathematik und speicherte die Lernvorgaben einmal. Alle weiteren
Eingaben erfolgten im Kinderzugang. Das Kind wählte zwei künstliche
Fotos im Dateidialog, bestätigte den Zuschnitt des ersten Fotos und
gab beide zusammen ab. Beim Schließen von Chrome gab es genau einen
Schultag und einen wartenden Auftrag.

Der Worker verarbeitete beide Seiten bei geschlossenem Browser. Der
Test verglich die Prüfsumme jeder übertragenen Bildkopie mit der
gespeicherten Seite. Jedes Bild kam zweimal vor. Danach entstanden
ein Einstieg mit beiden Quellen und eine weitere Etappe mit einer
Quelle, jeweils auf der bestätigten Revision. Die sechs simulierten
Anfragen liefen durch die regulären Adapter. Es gab sechs
Verbrauchsbelege, zwei unbegonnene Runden mit je vier Aufgaben,
keine Antworten und keine Lernzeit.

Im Webbuild von `1.38.197+352` waren beide Schaltflächen auch nach
einer richtigen Antwort als „Brüche Bereit“ beschriftet. Die erste
führte wieder zur gespeicherten Rückmeldung. Nur die Position in der
Liste unterschied sie von der zweiten Schaltfläche.

Der Webbuild von `1.38.198+353` nummerierte beide Schritte. Der Test
öffnete bei 390 Pixeln Schritt 1, startete die Runde und trug Zähler
und Nenner ein. Eine neue Anmeldung bei 1280 Pixeln zeigte dieselbe
Rückmeldung. Der Lernweg meldete eine bearbeitete und sieben offene
Aufgaben. In der Liste stand bei Schritt 1 „1 von 4 bearbeitet“ und
bei Schritt 2 „Bereit“. Der Klick auf Schritt 2 öffnete die zweite
Runde mit dem Hinweis auf die zwischenzeitliche Übung. Sie blieb
ungestartet. Zwei weitere Worker-Durchläufe änderten weder die sechs
Buchungen noch die einzige Antwort.

Der [Browserablauf](../qa/photo_school_day.mjs) wartet bei der
Einführung 1,2 Sekunden. Damit überschreitet er die Speicherfrist von
900 Millisekunden. Mit dem Webcode von `fdf689dc` führte schon das
Lesen zu einem leeren Entwurf. Traf diese Änderung zwischen dem Abruf
des Lernschritts und der Wahl von „Erst selbst probieren“ ein, lehnte
die API die inzwischen veraltete Revision ab.

Mit der Korrektur beobachtete der Test bis zur ersten Eingabe keinen
Entwurfsaufruf. Die Aktion gelang auf Anhieb. Der Server prüft die
Revision unverändert. Ein vorhandener Entwurf lässt sich weiterhin
bewusst löschen, auch während die erste Speicherung noch läuft.

### Verlorene Rückmeldung nach dem Speichern

Am 21.12.2026 unterbrach ein lokaler Test die erste Rückmeldung nach
einer Bruchantwort. Eine temporäre Kopie des [Browser-Treibers](../qa/browser_network_guard.mjs)
ließ die Anfrage bis zur erfolgreichen Antwort der isolierten API
laufen. Erst dann brach sie die Übertragung an Flutter ab. Vor dem
nächsten Tippen wartete der Test drei Sekunden. Das Konto, beide Bilder
und die Anbieterantworten waren künstlich.

Im Webbuild `1.38.198+353` war der Versuch bereits gespeichert. Dadurch
war auch der Entwurf abgeschlossen. Die App sendete dieselbe Eingabe mit
der alten Entwurfsrevision. Die API lehnte das mit HTTP 409 ab. Die App
meldete eine Änderung auf einem anderen Gerät, obwohl nur ein Browser
geöffnet war.

Mit `1.38.199+354` blieb die Eingabe lokal erhalten. Bei ungeklärtem
Ergebnis sendete die App für diese Eingabe weder einen Entwurf noch eine
weitere Antwort von selbst. Zwei getrennte Durchläufe begannen bei
390 Pixeln.

- „Gespeicherten Stand laden“ zeigte die Rückmeldung über einen Lesezugriff.
- „Antwort prüfen“ verwendete denselben Antwortschlüssel. Der Server lieferte
  den bereits gespeicherten Versuch.

Nach erneuter Anmeldung bei 1280 Pixeln gehörte die Rückmeldung in beiden
Fällen zu genau diesem Versuch. Die Datenbank enthielt je einen Schultag,
zwei Runden mit je vier Aufgaben, genau eine Antwort und die ursprünglichen
sechs Verbrauchsbelege. Der zweite Lernschritt blieb ungestartet.

Die [Flutter-Tests](../app/test/answer_retry_identity_test.dart) prüfen
zusätzlich die Wiederholung einer falschen Antwort, HTTP 408 und 502
sowie eine abgelehnte Eingabe mit HTTP 422. Eine eindeutige Ablehnung und
neue Eingaben erlauben weiter die normale Entwurfsspeicherung. Echte
Revisionskonflikte bleiben sichtbar. Die Unterbrechung im Browser war
eine gesonderte lokale Probe. Ein erst nach dem erneuten Abruf eintreffender
Serverabschluss und ein Verlust auf physischer Hardware bleiben offen.

### Rückmeldung nach gestörter Übertragung auf Android

Am 21.12.2026 begann die Probe mit derselben Elterneinrichtung und zwei
künstlichen Fotoimporten im lokalen Flutter Web. Nach der automatischen
Vorbereitung übernahm ein Pixel-6-Emulator mit Android 15 (API 35) die
erste Runde. Der [separate Testbuild](../app/qa/fraction_device_main.dart)
von +354 lief im Flugmodus. Die Verbindung zur isolierten API führte
über ADB und ein nur für diesen Test verwendetes lokales HTTPS-Zertifikat.

Das Kind änderte die letzte Ziffer eines bereits gespeicherten
Bruchentwurfs und tippte vor Ablauf der 900 Millisekunden auf „Antwort
prüfen“. Ein temporäres Prüfskript ersetzte erst die erfolgreiche
API-Antwort durch HTTP 502. Nach mehr als drei Sekunden blieb
„Gespeicherten Stand laden“ verfügbar. Es gab keinen nachträglichen
Entwurf und keinen HTTP 409.

Zwei vollständige Wiederholungen zeigten jeweils dreimal „Richtig!“ und
„Weiter“. Das gelang beim Nachladen, nach dem Kaltstart sowie nach Löschen
der lokalen Test-App-Daten und erneuter Kinderanmeldung. Die drei
Lesezugriffe lieferten dieselbe Versuchs-ID. Die [Datenbankprüfung](../backend/tests/test_math_photo_browser.py)
bestätigte je Lauf einen Schultag, einen Start, eine selbstständig richtige
Antwort und die sechs ursprünglichen Verbrauchsbelege aus simulierten
Anbieterantworten. Die zweite Viererrunde blieb unangetastet.

Im ersten Anlauf schlug die Abschlussprüfung nach den drei sichtbaren
Rückmeldungen fehl. Die genaue Prüfzeile wurde dabei nicht erfasst. Der
lokale Server bekam in den Wiederholungen mehr Zeit zum Beenden und
brauchte einmal 11,5 Sekunden, länger als die ursprünglichen zehn.
Die Störung wurde im lokalen Testaufbau eingespielt. Eine Prüfung
auf einem physischen Gerät steht aus.

### Bruchfelder mit geöffneter Android-Tastatur

Am 21.12.2026 lag im Testbuild von `0c466c74` der neu eingeblendete
Knopf „Eingabe zurücksetzen“ zwischen der Frage und dem Zähler. Die
erste Ziffer verschob beide Felder. Ein Tipp an der bisherigen Stelle
des Nenners ließ den Fokus im Zähler. Die Eingabe ließ sich vor dem
Abschicken korrigieren. Zurücksetzen und Wiederherstellen stehen jetzt
unter den Eingabefeldern. Die [vier Widgettests](../app/test/unit_fraction_input_position_test.dart)
prüfen die Feldgrenzen, den Tipp an der alten Position und beide
Korrekturschritte. Beim ersten Durchlauf mit großer Schrift musste der
Test das Feld zunächst sichtbar scrollen. Danach zeigten alle vier Fälle
vor der Änderung eine Verschiebung und bestanden mit der Korrektur.

Der zweite Geräteversuch verwendete einen neuen künstlichen Haushalt.
Die [lokale Mathe-Fotoreise](../backend/tests/test_math_photo_browser.py)
lieferte den Aufbau. Ein temporärer Testadapter ersetzte nur den letzten
Browserabschnitt durch die manuelle Android-Bedienung. Die Eltern stellten
einmal in Chrome vier Aufgaben ein. Die zwei künstlichen Fotos wurden im
Kinderzugang in Chrome hochgeladen. Die erste Prüfung des lokalen
HTTPS-Zugangs war zuvor abgebrochen. Ein separater, gegen das lokale
Zertifikat geprüfter Abruf bestätigte den Zugang vor der Geräteprüfung.

1. Im [Android-Testbuild](../app/qa/fraction_device_main.dart) als Kind
   anmelden und über „Heutige Heftseiten“, „Mit diesen Seiten weiter“ und
   „Alle Lernschritte“ den ersten von zwei „Brüche“-Schritten öffnen.
   Einheit starten, die Einführung lesen und „Erst selbst probieren“
   wählen. Beide Prüfzeitpunkte ergaben null gespeicherte Entwürfe.
2. Bei sichtbarem Gboard die erste Ziffer tippen. Vor und nach dieser
   Eingabe lagen die Mittelpunkte der Felder bei (304, 1168) und
   (304, 1341) in physischen Pixeln. Auch die vier Grenzen je Feld
   stimmten überein. Der Tipp auf die bisherige Mitte des Nenners
   fokussierte ihn. Erst mit dem Fokuswechsel scrollte die App die
   Felder etwas nach oben. Den Nenner über Gboard eingeben und bei
   sichtbarer Tastatur „Antwort prüfen“ wählen.
3. Den Prozess beenden und kalt starten. „Rückmeldung ansehen“ zeigte
   „Richtig!“ und „Weiter“. Danach nur den Speicher des Testpakets
   leeren und erneut anmelden. Der Lernweg meldete eine von acht
   Aufgaben. Schritt 2 zeigte den Hinweis auf zwischenzeitliche Übung.
   Den Schritt ohne Start verlassen, indem der Testprozess erneut
   beendet wird. Nach dem Kaltstart dieselbe Rückmeldung öffnen.

Der abschließende Abgleich bestätigte einen Schultag, zwei Schritte mit
je vier Aufgaben, genau einen Start und dieselbe selbstständig richtige
Antwort. Zwei Entwurfsstände blieben von der Antwort getrennt. Auch
nach zwei weiteren Worker-Durchläufen gab es dieselben sechs simulierten
Verbrauchsbelege. Der erste Schritt war aktiv, der zweite ungestartet.

Im früheren Versuch führte der ausdrückliche Rückweg aus der ersten
Runde zum gespeicherten Zustand `paused`. Die für einen Kaltstart
vorgesehene Abschlussprüfung auf `active` schlug dort fehl. Die
Datenbank enthielt genau eine Pause, einen Start und eine richtige
Antwort. Der zweite Versuch prüfte den Kaltstart ohne diese Aktion.
Die simulierte Uhr erlaubt hier keine Aussage zur gemessenen Lernzeit.
Die native Fotoauswahl, echte Anbieter und physische Geräte sind durch
diesen kombinierten Ablauf nicht geprüft.

Das ist ein lokaler Test mit SQLite, einem künstlichen Haushalt und
festen HTTP-Antworten. Die Qualität einer tatsächlichen Fotoerkennung
oder einer extern erzeugten Aufgabe lässt sich daraus nicht ableiten.

### Gleichnamige Lernschritte auf Android

Eine lokale Variante der [Beispielansicht](../app/test/fixtures/study_path_preview.dart)
enthielt zwei vorbereitete Schritte mit dem Titel „Brüche“. Die erste
Runde hatte eine von vier bearbeiteten Aufgaben, die zweite keine.
Jede Zielseite zeigte ihre eigene Beispielkennung. Der Test nutzte
das separate Debug-Paket `.updateprobe` auf einem frischen Pixel-6-Emulator
im Flugmodus. Die Lernansicht las die Antworten aus einem lokalen
`MockClient`. Der reguläre Updatecheck meldete erwartungsgemäß die
fehlende Verbindung.

Mit aktivem TalkBack öffnete ein Doppeltipp „Alle Lernschritte“.
Zwei Wischgesten nach rechts bewegten den sichtbaren Fokus nacheinander
auf Schritt 1 und Schritt 2. Der Doppeltipp öffnete die zweite
Beispielrunde. Nach der Rückkehr ließ sich die erste Runde getrennt
auswählen und öffnen. Bei Android-Schriftfaktor 2,0 waren beide
Fokusrahmen und die vollständigen Beschriftungen sichtbar. Der native
Bedienungshilfenbaum meldete „Schritt 1 · Brüche 1 von 4 bearbeitet“
und „Schritt 2 · Brüche Bereit“ als anklickbare Schaltflächen.

Der [Widgettest](../app/test/study_path_repeated_titles_test.dart)
prüft zusätzlich die Nummern nach einer Suche. Schritt 2 behält seine
Nummer, auch wenn Schritt 1 ausgeblendet ist. Die native Prüfung
umfasste Gesten und Navigation. Ton, angemeldeter Betrieb, physische
Hardware und eine vollständige Barrierefreiheitsprüfung bleiben offen.

### Mobiler Elternbrowser

Ein gezielter Chromium-Test bei 390 Pixeln setzte in der Elternansicht
Mathematik auf fünf und Biologie auf drei Aufgaben. Beide Werte wurden
der jeweils richtigen Fach-ID zugeordnet und nach Schließen und
Wiederöffnen angezeigt. Ein zweiter, älterer Eltern-Tab konnte die
neueren Vorgaben nicht überschreiben. Das Speichern und Wiederöffnen
erzeugte keine KI-Aufträge. Dies belegt die Einstellung der Aufgabenzahl,
nicht die Ausgabe aller Lernplaner oder die Bedienung auf einem
physischen Android-Gerät.
