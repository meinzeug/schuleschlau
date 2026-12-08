# Brüche: Abnahme vom Heftfoto bis zur nächsten Lernrunde

Status: Prüfplan. Er ist kein Nachweis eines Anbieteraufrufs oder einer
Geräteabnahme. Die vorhandenen Foto- und Lernweg-Tests verwenden getrennte
Testdatenbanken. Ihre Ergebnisse dürfen nicht zu einem durchgängigen Nachweis
zusammengezählt werden.

## Erst lokal, dann mit echtem Anbieter

1. Einen einzigen isolierten SQLite-Testbetrieb mit künstlichem Familienkonto,
   frischem Datenordner und lokal gebautem Flutter-Web starten. Der Browser
   bleibt während des ganzen Ablaufs in derselben Sitzung bei 390 × 844 Pixeln.
   Die Browser-Netzwerkfreigabe bleibt auf den Testserver beschränkt. Keine
   Produktivdatenbank, kein Produktivkonto und kein laufender Produktivworker.
2. Zuerst ein künstlich gezeichnetes, eindeutig lesbares Bruchfoto aus
   [dem Testsatz](../testdata/notebook_synthetic/manifest.json) mit simulierter
   Anbieterantwort verwenden. Das Kind wählt die Datei über „Fotos auswählen“,
   übernimmt die Vorschau und gibt sie ab. Das ist der reguläre Upload, nicht
   ein Ersatz per API-Upload. Falls der Bildeditor Bytes neu kodiert, den
   Digest der tatsächlich abgegebenen Bilddatei separat vom Digest der
   ausgewählten Fixture führen.
3. Das Material aus genau dieser Upload-Antwort wiederfinden. Vor der ersten
   Verarbeitung Kind, Schultag, Dateidigest und eindeutige Materialkennung
   prüfen. Unbestätigte oder geänderte Revisionen nicht als Quelle ausgeben.
   Nur die von dieser Sitzung angestoßenen Aufträge verarbeiten. Eine zweite
   API-Einreichung darf die Browseraktion nicht ersetzen oder duplizieren.
4. Ohne Antwort und ohne Start prüfen, dass „Lernweg“ die gespeicherte Runde
   und „Einheit starten“ anzeigt. Die angezeigte Blockzahl muss zum selben
   Schultag passen. Die Datenbank muss null Versuche, null aktive Sekunden und
   die bestätigte Materialrevision als Quelle dieser Runde ausweisen. Erst ein
   ausdrückliches Antippen von „Einheit starten“ öffnet die Fragen.
5. Die gesprochene bzw. zugängliche Bezeichnung, Bruchdarstellung und Grafik
   im 390-Pixel-Browser mit der Referenz vergleichen. Beim gemischten Bruch
   9/4 bedeuten zwei volle Balken und ein Viertel genau dasselbe wie 2 1/4.
   Eine andere Aufgabe muss an ihrer eigenen belegten Darstellung gemessen
   werden. Texttreffer allein weisen keine lesbare Grafik nach.
6. Den gleichen Ablauf erst nach bestandener Simulation ausdrücklich mit dem
   begrenzten echten Anbieterpfad ausführen. Modell, Route, Reservierung,
   Familienlimit und Budget vor jedem tatsächlichen Versand prüfen.
   Ein einzelner gültiger Block ist ein erfolgreicher Einstieg, aber noch
   keine belegte Anschlussrunde. Kein zusätzlicher bezahlter Durchlauf nur
   für eine höhere Blockzahl. Fehler, unklare Abschriften oder unbekannte
   Kosten genau ausweisen; keine stillen Wiederholungen.

Als Ergebnis nur die fachlich geprüften Beobachtungen, die technische
Zuordnung zur künstlichen Quelle und die tatsächlich reservierten bzw.
abgerechneten Kosten festhalten. Keine Zugangsdaten, Sitzungsdaten oder
Produktivinformationen in Testausgaben. Die mobile Browserabnahme ersetzt
keinen Test auf einem Android-Gerät.

## Verifizierter Teilstand vom 8. Dezember 2026

Drei lokale Browsertests bestanden: identische Seite erneut abgeben, zwei
verschiedene Seiten getrennt abgeben und ein einzelnes Bruchfoto mit
Vorbereitung abgeben. Der letzte Fall beobachtet genau einen regulären
Vorbereitungsauftrag für denselben Schultag. Der Upload-Beleg stimmt mit
Kind, Tag, Materialkennung und Revision überein. Die Prüfsumme über die
serverseitig normalisierte JPEG-Datei stimmt mit Datensatz und
gespeichertem Bildbeleg überein. Dieser Teilstand prüft nicht die
Gleichheit von Browser-, Original- und Serverbytes.

Der Auftrag ist eingereiht, aber nicht verarbeitet: Es gibt eine Reservierung,
keinen abgerechneten Aufruf, keine Lernrunde und keine Antworten. Die
Erkennung wurde danach im unten beschriebenen simulierten Lauf geprüft.
Der sichtbare Lernweg in derselben Sitzung und der echte Anbieterpfad
sind noch offen.

### Simulierter Erkennungsschritt

Im selben 390-Pixel-Kinderbrowser löst die Abgabe des künstlichen
Bruchfotos den Auftrag aus. Die simulierte Texterkennung nimmt genau
einen Auftrag für dieselbe Heftseite an. Gespeichert werden die
Abschrift und ihr Herkunftsbeleg mit passender Prüfsumme. Die Seite
bleibt unbestätigt, der Schultag wartet auf die Elternprüfung. Nach
Neuladen und Öffnen von „Fotos ansehen“ ist der Hinweis sichtbar.
Das Kind kann die Seite nicht bestätigen und noch keine Lernrunde
starten. Es gibt keine Antworten und keine abgerechneten Kosten.
Getestet wurde der Ablauf mit einer simulierten Antwort, nicht die
Erkennungsqualität eines echten Anbieters.


### Elternfreigabe und Grenzen des ersten Lernpakets

Ein getrennt ausgeführter API-Test mit demselben künstlichen Foto bestätigt:
Der Kinderzugang kann die Abschrift nicht freigeben. Eine veraltete
oder falsche Revision wird abgewiesen. Die Elternfreigabe bindet die
bestätigte Abschrift an die gespeicherte Erkennung; Wiederholen erzeugt
keine weitere Revision. Dabei beginnt keine Lernrunde.

Für dieses Foto liefert der allgemeine Grafikplan des ersten Paketteils
keinen Kandidaten: Die belegten Beispiele sind unechte Brüche mit einem
Ganzzahlanteil und einem Rest. Das vorhandene Ganzes-Rest-Rezept ist auf
den separaten Einzelrundenpfad beschränkt. Es darf nicht durch eine Grafik
für einen echten Bruch oder durch unbelegten Modelltext ersetzt werden.
Der nächste positive Test muss einen eigenen versionierten Paketbeleg an
die bestätigte Quellrevision und die ausgewählte Fachgruppe binden. Erst
dann sind die startbereite Einheit und der bewusste Start im ursprünglichen
Kinderbrowser abzunehmen. Dieser Befund ist kein Nachweis fehlender
Anbieterfähigkeit und rechtfertigt keinen zusätzlichen bezahlten Aufruf.

### Lokaler Paketpfad mit bestätigtem Beleg

Ein weiterer isolierter Test verarbeitet das künstliche Foto mit simulierter
Erkennung, bestätigt die genaue Revision im Elternzugang und lässt den
regulären Worker den ersten Paketteil vorbereiten. Dabei ist
`MIXED_FRACTION_ENTRY_ENABLED` ausdrücklich nur im Test eingeschaltet.
Der lokale Pfad greift bei einer passenden bestätigten Mathematikseite und
zwei unterschiedlichen, wörtlich belegten Ganzes-Rest-Beispielen. Vor dem
Veröffentlichen wird die Quellbindung erneut geprüft. Andere Fälle laufen
weiter über die bisherigen Prüfungen.

Das Ergebnis ist eine startbereite Einheit mit zwei Aufgaben, genau der
bestätigten Quelle, null Versuchen und null aktiven Sekunden. Nach der
simulierten Erkennung wurde kein Modell zur Aufgabenerstellung aufgerufen
und für die lokale Vorbereitung wurden null Kosten und null Tokens
abgerechnet. Getrennt davon prüft ein Snapshot-Test, dass die Lösungsgrafik
beim Üben verborgen bleibt, nach Abschluss erscheint und nach einer
Quelländerung wieder verborgen bleibt. Der lokale API-Test ersetzt weder
den sichtbaren Ablauf im Kinderbrowser noch eine Abnahme auf einem Gerät.

Der reguläre Browser fordert zusätzlich den bestehenden Lernstart mit
Vorwissenscheck an. Der lokale Pfad darf diese geprüfte Aufgabe nicht
ersetzen. In dieser Variante bleiben die reservierte Bruch-Grundlagenfrage
und ihr Antwortformat erhalten; nur die zweite Aufgabe wird aus dem
bestätigten Beispiel abgeleitet. Andere Vorwissenspläne werden nicht durch
diesen lokalen Pfad ersetzt. Gezielte Tests prüfen die Zuordnung und weisen
einen veränderten Beleg zurück. Die mobile Gesamtabnahme ist separat.

### Gezielter Durchlauf im 390-Pixel-Kinderbrowser

Der gezielte Browserfall ist mit 390 × 844 Pixeln bestanden. Die Datei
wurde im Kinderbrowser ausgewählt, zugeschnitten und abgegeben. Nach genau
einer simulierten Erkennung zeigte dieselbe Sitzung den Hinweis auf die
ausstehende Elternprüfung. Eine getrennte, authentifizierte Elternanfrage
bestätigte die genaue gespeicherte Revision. Anschließend startete das Kind
die Vorbereitung, öffnete den Lernweg und wählte „Weiterlernen“.

Die Zielseite zeigte „Einheit starten“. Es gab keinen Startaufruf, keine
Antworten und keine Lernzeit. In der gespeicherten Einheit stehen der
vorhandene Vorwissenscheck zur Bedeutung von Brüchen und die quellgebundene
Anwendung `9/4 → 2 1/4`. Der Lernstart und die Quellenrevision bleiben
nachvollziehbar gespeichert. Die eigentliche Paketvorbereitung brauchte
keinen weiteren Anbieteraufruf und rechnete null Kosten und null Tokens ab.

Das ist kein Test der Elternoberfläche, physischer Geräte, tatsächlicher
Anbieterqualität oder der grafischen Lösung nach einer im Browser
eingegebenen Antwort. Die vollständige Browserregression wird separat
bewertet.

### Antwort, Rückmeldung und Lösung am selben Handy-Browser

Ein zweiter, gezielter Durchlauf hat den ausdrücklichen Start, die
unveränderte Vorwissensfrage und die Bruchaufgabe in derselben Kinderansicht
geprüft. Vor der Eingabe zeigt die bei 390 Pixeln aufgenommene
Aufgabe die 9 über einem waagerechten Bruchstrich und die 4 darunter.
Das leere Antwortfeld und der Barrierefreiheitsbaum geben die Lösung
nicht vor. Eine tatsächliche Screenreader-Ausgabe wurde nicht geprüft.
Die Antwort `9/4` war beim Wert richtig, aber nicht in der verlangten Form. Die genaue Rückmeldung blieb nach dem Neuladen erhalten.
Die Lösung blieb bis dahin verborgen. Nach dem ausdrücklichen erneuten
Versuch wurde `2 1/4` als richtig bewertet; der Versuch ist als Wiederholung
hinterlegt und zählt nicht als neuer selbstständiger Erstversuch.

In der geöffneten Lösung zeigte die Mobilansicht zwei ganze Kreise und
einen zu einem Viertel markierten Kreis. Die Prüfung kontrollierte zudem
die zugänglichen Beschriftungen, die gespeicherten Versuche und die
Zuordnung zur Kompetenz für gemischte Zahlen. Für die Vorbereitung wurden
weiterhin null Kosten und null Tokens abgerechnet. Der reguläre
Folgeauftrag nach dem Abschluss war nur reserviert und noch nicht
ausgeführt. Das ist keine Abnahme echter Anbieter oder eines
physischen Geräts.

Die gezielte Backend-Prüfung bestand mit 57 Fällen. Die drei
Foto-zu-Lernweg-Varianten bestanden zusätzlich in einem getrennten,
nur per Unix-Socket erreichbaren PostgreSQL-16-Testcluster: Bestätigung
ohne Vorbereitung, Ablehnung ohne passenden Beleg und startbereite
lokale Einheit mit passendem Beleg. Das Schaltsignal bleibt standardmäßig
deaktiviert; diese Abnahme hat es nicht in der Produktion gesetzt.

### Foto-Einstieg direkt im Matheheft

Im 390-Pixel-Browser öffnete das Kind sein Matheheft und tippte dort
auf die Foto-Schaltfläche. Der Browser wechselte zur Fotoansicht
desselben Kindes. Das ausgewählte und zugeschnittene künstliche Bild
wurde genau einmal für den richtigen Schultag abgegeben. Nach der
simulierten Erkennung blieb die Seite bis zur Elternprüfung gesperrt.
Der Klick allein bestätigt weder das Fach noch die Quelle. Der Test
nutzt keine echten Schülerdaten und keinen externen KI-Anbieter.

Ein zusätzlicher 390-Pixel-Durchlauf nutzt nach dem Kinder-Upload eine
getrennte Eltern-Browsersitzung. Der Klick auf „Stimmt, weiter“ fragt die
tatsächliche Aufgabenvorschau ab und bestätigt genau die angezeigte
Quellenrevision. Die Regel und die gerechneten Beispiele wurden nicht zu
verbindlichen Hausaufgaben. Danach konnte das Kind dieselbe bestätigte
Quelle für den Lernweg nutzen, ohne dass die Einheit schon gestartet war.
Die Bilderkennung war simuliert; der Vorgang hat keine Anbieterkosten erzeugt.

### Elternkorrektur bei wartender Vorbereitung

Am 08.12.2026 bestätigte ein getrennter Elternzugang die geänderte
Überschrift einer künstlichen Seite nach Einplanung des ersten Auftrags.
Der Worker verwarf die alte Revision, veröffentlichte keine Einheit und
löste keinen Anbieteraufruf aus. Im Mobilbrowser (390 Pixel) erschien der
Hinweis zur geänderten Heftseite. Erst der bewusste Klick auf „Mit den
aktuellen Seiten neu vorbereiten“ legte genau einen neuen wartenden Auftrag für
die neue Revision an. Der Test lässt den neuen Auftrag bewusst unausgeführt;
er ersetzt nicht den getrennten PostgreSQL-Nachweis für ältere Antworten.
