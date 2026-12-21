# Kleiner Heftfoto-Pilot: technischer Prüfpfad

Der private Prüfpfad ist ohne geschützten Betreiber-Nachweis inaktiv. Reguläre
Tarife, Konten, frühere Runden, Elternrechte und allgemeine Anbietereinstellungen
ändern sich nicht.

- Ein Kinder-Upload samt Abgabe genügt. Die Abgabe wird dauerhaft gespeichert.
  Wenn anschließend der zeitlich begrenzte Nachweis für genau diese Abgabe
  vorliegt, findet der Worker sie auch nach einem Neustart wieder.
- Die beiden Bildlesungen sind getrennte, einmalige Aufträge auf demselben
  Foto mit eigenen Anbieter- und Kostenbelegen. Die Gegenprüfung entscheidet,
  welche Teile verwendet werden können; menschliche Zustimmung wird nicht
  simuliert. Unklare oder widersprüchliche Stellen bleiben ausgeschlossen.
- Erst nach beiden gespeicherten Prüfungen kann die eng begrenzte erste
  Mathe-Runde reserviert werden. Sie setzt einen unterstützten Bruchstoff,
  die passende App-Fähigkeit und eine zweite Fassung des Betreiber-Nachweises
  voraus. An das Textmodell gehen nur Thema, Stufe und Methode, nicht das
  Heftfoto oder abgeschriebener Heftinhalt. Das Kind startet selbst.
- Ein kurzfristiger Datenbankkonflikt lässt die schon gespeicherte Prüfung
  stehen. Ein gescheiterter Anbieteraufruf wird nicht automatisch wiederholt.
  Ohne nachweislich gültige Freigabe und Kostenreserve wird nichts gesendet.
  Pro Anfrage begrenzt der private Pfad die Reserve auf höchstens 3,60 Euro
  einschließlich Wechselkurs und Gebührenpuffer. Die Begrenzung ist Teil der
  exakten Routenbindung und ändert keine normalen Reservierungen. Die
  Schätzung vor dem Versand und die tatsächliche Abrechnung bleiben getrennt.

Die automatisierten Tests arbeiten mit künstlichen Fotos und fangen die
Anbieteranfrage lokal ab. Sie sind kein Nachweis echter Anbieterleistung.
Vor der Live-Abnahme: geprüften Release verwenden, die reale Route und
Kosten vorab begrenzen und nur ein künstliches Foto mit einem isolierten
Testkonto nutzen. Danach beide Lesungen, die Mathe-Runde und das Starten,
Antworten und Wiederöffnen getrennt nachweisen. Keine echten Kinderdaten
übermitteln, keine Kundenzugänge freigeben. Daten oder Zugangsdaten nicht
in Git oder Logs übernehmen.

## Lokale Browserprüfung am 20.12.2026

Der [Chrome-Test](../backend/tests/test_photo_local_browser.py) prüft
den Ablauf mit der gemeinsamen Flutter-Weboberfläche und einer isolierten
SQLite-Datenbank. Das künstliche Kinderkonto hat keinen aktiven Familientarif.
Bei 390 × 844 Pixeln wählt es [eine künstliche Bruchseite](../testdata/notebook_synthetic/brueche-gemischt.jpg)
aus, schneidet das Bild zu und gibt es einmal ab.

1. Ohne Freigabe ist die Abgabe gesperrt. Es gibt keinen Auftrag und
   keinen Verbrauch. Der Browser schließt alle Tabs.
2. Der [Testaufbau](../backend/tests/private_photo_browser_fixture.py)
   erstellt einen befristeten Nachweis für genau diese Abgabe, Fotoversion
   und drei Routen. Der Worker setzt denselben Auftrag zur Vorbereitung fort.
   Die beiden Bildanfragen enthalten dieselben gespeicherten Bildbytes.
   Die Textanfrage enthält als Lernkontext nur Thema, Stufe und Methode.
   Die HTTP-Anfragen bleiben in einem lokalen Testtransport.
3. Nach dem Öffnen des Schultags ist genau eine Runde mit fünf Aufgaben
   bereit. Vor dem ausdrücklichen Start gibt es weder Antworten noch
   Lernzeit. Die erste Aufgabe fragt, wie viele Viertel ein Ganzes ergeben.
   Das Kind gibt 4 ein und sieht „Richtig!“.
4. Zwei neue Tabs derselben Sitzung öffnen die Runde nacheinander bei
   390 × 844 und 1280 × 844 Pixeln. Beide zeigen „Richtig!“ und „Weiter“.
   Die gespeicherte Rückmeldung verweist beide Male auf denselben einzigen
   Antwortversuch. Es bleibt bei drei getrennten Auftrags- und
   Verbrauchsbelegen. Der reguläre Familientarif bleibt inaktiv.

Die Sichtprüfung zeigte in beiden Breiten die vollständige Frage, die
eigene Antwort und die Rückmeldung zusammen. „Weiter“ war am unteren
Bildrand frei sichtbar. Auf dem schmalen Bildschirm kürzt die Kopfzeile
den Thementitel auf „Gemischte Zah…“.

Die beiden simulierten Lesungen verwenden die Überschriften und Formeln
der künstlichen Seite. Die spezielle Fünf-Aufgaben-Runde verlangt die
passende serverseitige Lernplanung. Eine andere Testabschrift mit zusätzlicher
Beschreibung des Rechenwegs erfüllte diese Vorgabe im Vorversuch nicht.
Es gab keine externen Anfragen und keine echte Abrechnung. Die Prüfung
belegt weder Erkennungsqualität noch die Einrichtung einer Live-Freigabe
oder die Bedienung auf einem physischen Gerät.

## Getrennte Android-Prüfung am 20.12.2026

Auf einem leeren Pixel-6-Emulator (Android 15, API 35) lief die
[Debug-App mit lokalem Testzugang](../app/qa/fraction_device_main.dart).
Die normale signierte App war getrennt installiert. Der Test verwendete
eine frische SQLite-Datenbank, den obigen Testaufbau und Caddy auf
Loopback. Die temporäre Gerätesteuerung bediente die Oberfläche über ADB.

1. Nach einer Kinderanmeldung über „Mehr“, „Hefte“ und „Seiten hinzufügen“
   die Android-Bildauswahl öffnen. Nach „Zurück“ blieb der eine Schultag
   ohne Seite oder Auftrag bestehen.
2. Erneut öffnen und die einzige, künstliche Seite auswählen. Rechts
   und unten den Rand mit dem Zuschneiderahmen kürzen. „Foto übernehmen“
   und „Fotos abgeben“ antippen. Die gespeicherte Abgabe war ohne
   Nachweis gesperrt. Es gab eine Seite, null Aufträge und null Buchungen.
3. Die Test-App vollständig beenden. Im lokalen Testaufbau die Freigabe
   genau dieser Abgabe vorlegen und die drei simulierten Aufträge durch
   den Worker ausführen. Bis zur Bereitschaft blieb der App-Prozess
   beendet. Die neue Runde hatte fünf Aufgaben, keine Lernzeit und
   keine Antworten.
4. Beim Kaltstart die Runde „Gemischte Zahlen“ auf „Heute“ öffnen und
   „Erst selbst probieren“ wählen. Auf der sichtbaren Android-Tastatur
   4 tippen und direkt darüber „Antwort prüfen“ wählen. Nach „Richtig!“
   die App erneut vollständig beenden. Beim nächsten Kaltstart zeigte
   „Rückmeldung ansehen“ dieselbe Frage, die 4, „Richtig!“ und „Weiter“.

Genau eine Anmeldung, eine Abgabe, ein Start und ein Antwort-POST
erreichten die API. Der [Abgleich](../backend/tests/private_photo_browser_fixture.py)
fand eine bestätigte Quellenrevision, einen durchgängig identischen
Antwortversuch und drei jeweils einmal ausgeführte Aufträge mit drei
Verbrauchsbelegen. Der reguläre Familientarif blieb inaktiv. Eine frühere
Probe endete nach der Vorbereitung durch Abbruch des lokalen Testservers.
Die Zahlen gelten für den vollständigen neuen Lauf.

Testpaket, Weiterleitung, künstliches Bild, Testdaten und lokales Zertifikat
wurden entfernt. Die Prüfung umfasst die erste Antwort und ihre Wiederaufnahme.
Eine echte Anbieterleistung, der Abschluss aller fünf Aufgaben, die signierte
App und physische Hardware bleiben außerhalb dieser Probe.

## Meldung bei fehlendem Zugang

Im Android-Versuch am 20.12. zeigte die App für die gesperrte Abgabe
ein Aufruf- oder Kostenlimit an. Der Familienzugang war inaktiv.
Die schreibfreie Prüfung für einen weiteren Versuch fasste beides unter
`quota_exhausted` zusammen.

Ab 1.38.196 meldet sie bei fehlendem Zugang `access_changed`. Die
Oberfläche erklärt, dass die Vorbereitung für dieses Konto gerade nicht
freigeschaltet ist. Bereits gespeicherte Aufgaben bleiben nutzbar.
Bei tatsächlich ausgeschöpftem Budget oder Aufruflimit bleibt
`quota_exhausted` erhalten. Der Browserfall prüft die neue Meldung und
das fehlende Angebot zum Fortsetzen. Die getrennte Freigabe und die
Reservierungsregeln bleiben unverändert.
