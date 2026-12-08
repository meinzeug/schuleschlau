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
