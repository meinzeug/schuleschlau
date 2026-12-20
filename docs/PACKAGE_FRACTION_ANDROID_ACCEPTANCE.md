# Native Abnahme: vom Matheheft zur Bruchaufgabe

**Status: abgegrenzter Android-35-Emulatortest am 08.12.2026
bestanden, physisches Gerät und störungsfreier Transport nicht abgenommen.**
Die Browserabnahme ist separat in
[PACKAGE_FRACTION_BROWSER_ACCEPTANCE.md](PACKAGE_FRACTION_BROWSER_ACCEPTANCE.md)
dokumentiert. Der [frühere Redmi-14C-Test](ANDROID_PHYSICAL_2026_11_08.md)
öffnete Kamera und Systemauswahl, prüfte aber weder Zuschnitt und Upload noch
die Eingabe einer Bruchaufgabe. Der alte Android-Importtest
`qa/android_photo_import.py` endet vor „Weiter“ und Texterkennung. Seine
Bedienlogik ist eine Vorlage; den alten Konto- und Serverablauf nicht starten.

## Vorbereitung und Abbruchbedingungen

- Eigenen beschleunigten Emulator mit leerer Fotobibliothek oder ein
  ausdrücklich bereitgestelltes Testgerät nutzen. API-Stufe, Gerätemodell
  (bzw. Emulator), Tastatur und Test-Commit notieren. Nur ein eindeutig
  ausgewähltes ADB-Gerät bedienen. Bei fehlendem Gerät, fehlender Beschleunigung
  oder unpassendem Image keine Abnahme aus einem Software-Start ableiten.
- Getrenntes Debug-Paket mit dem vorhandenen Suffix `.updateprobe` verwenden,
  niemals die installierte reguläre App ersetzen oder deren Daten löschen.
  Kein Produktionskonto, echtes Kinderfoto, Provider-Schlüssel, Push oder
  produktives Firebase-Projekt. Vor dem Anmelden das tatsächliche Ziel im
  isolierten System bestätigen: `API_URL` explizit auf die Test-API setzen,
  Android-HTTPS-Prüfungen beibehalten, Backend separat und ohne Verbindung
  zur Produktionsdatenbank oder zu einem KI-Anbieter betreiben. Ist der
  Vertrauenspfad nicht eingerichtet, abbrechen, nicht TLS abschalten.
- Künstliche Familie mit getrennten Eltern-/Kinderzugängen, leere Datenbank
  und vorhandene künstliche Seite
  `testdata/notebook_synthetic/brueche-gemischt.jpg` verwenden. Die gewöhnlichen
  APIs, Speicherung und Auswertung laufen real; ausschließlich das
  Erkennungsergebnis liefern die geprüften Testdaten aus
  `backend/tests/photo_browser_processing_fixture.py`. Gemischte Brüche nur
  in dieser Testumgebung aktivieren. Vor dem Test den Hash der Quelldatei
  und währenddessen die serverseitige Bildquittung vergleichen.

## Lokaler Testaufbau

Der eigenständige Einstieg `app/qa/fraction_device_main.dart` startet die
reguläre Oberfläche. Er verweigert nichtlokale Ziele sowie Nicht-Debug-Builds
und vertraut ausschließlich dem eingebetteten, kurzlebigen Testzertifikat.

1. In einem neuen privaten Verzeichnis `/tmp/school-native.*` ein
   kurzlebiges Zertifikat mit SAN `IP:127.0.0.1` ablegen:
   `fixture-tls.pem` und `fixture-tls.key`, jeweils nur für den Besitzer
   lesbar. Das Zertifikat und vor allem der private Schlüssel gehören nicht
   ins Repository. Den Test mit einem frischen Verzeichnis starten.
2. `backend/tests/test_fraction_android_fixture.py` explizit mit
   `SCHOOL_NATIVE_FRACTION_FIXTURE` auf dieses Verzeichnis und `TMPDIR`
   dort ausführen. Er verlangt automatisch angelegte SQLite-Testdaten und
   bindet ausschließlich `127.0.0.1:18443`. Die Datei
   `fixture-ready.json` belegt, dass die lokale Test-API gestartet ist,
   nicht dass ein Gerät verbunden, eine Seite verarbeitet oder der Ablauf
   abgenommen wurde. Mit `fixture-stop` sauber beenden.
   Beim Beenden enthält `fixture-transport.json` ausschließlich aggregierte
   Zähler für das Laden der Einheit, das Laden der Sitzung, das Prüfen einer
   Antwort, das Laden eines Schultags bzw. der Fächerliste sowie sonstige
   Anfragen. Ein 2xx-Zähler belegt eine vollständig
   an den lokalen HTTP-Server übergebene Antwort, nicht den Empfang durch
   Android. Eine Anfrage, die vor HTTP scheitert, wird nicht erfasst.
   Keine IDs, URLs, Zugangsdaten, Fehlertexte oder Anfrageinhalte schreiben.
3. Das getrennte Direct-Debug-Paket mit
   `ORG_GRADLE_PROJECT_syntheticUpdateProbe=true`, Ziel
   `qa/fraction_device_main.dart`, `API_URL=https://127.0.0.1:18443/api`
   und `SCHOOL_NATIVE_QA_CERT` als Base64-kodiertem öffentlichen
   Testzertifikat bauen. Paket-ID per APK-Metadaten vor der Installation
   prüfen. Auf *diesem* Testgerät mit `adb -s <testgerät> reverse
   tcp:18443 tcp:18443` zur lokalen Test-API leiten. Die Weiterleitung
   und das Testpaket danach entfernen.

## Ablauf und Belege

1. Im Kindzugang ins Matheheft, Foto hinzufügen, die native Bildauswahl
   öffnen und zunächst mit „Zurück“ schließen. Der zugehörige Schultag
   bleibt sichtbar; es gibt noch keinen neuen Upload oder Erkennungsauftrag.
2. Dieselbe Auswahl erneut öffnen, die eindeutig indexierte Testseite
   wählen, zuschneiden und einmal abgeben. Oberfläche und API belegen
   genau eine gespeicherte Seite für diesen Schultag und einen abgeschlossenen
   simulierten Erkennungsauftrag. Der Zuschnitt kann den Dateihash ändern:
   Original und tatsächlich gesendetes Bild getrennt belegen, nicht
   Gleichheit mit den unveränderten Originalbytes erwarten.
3. Mit separater Elternsitzung in der regulären Oberfläche die Seite
   bestätigen. Die Revision steigt einmal; Beispiele erscheinen nicht als
   Pflichtaufgaben. Danach im Kindzugang „Im Hintergrund vorbereiten“ tippen.
   Die Bereitschaft zeigt „Einheit starten“ und bis zum bewussten Start
   gibt es weder eine beantwortete Aufgabe noch einen Startvorgang.
4. In der Bruchaufgabe mit der sichtbaren **nativen Tastatur** tippen,
   nicht mit ADB-Textinjektion. Bei `9/4` muss der richtige Wert bei
   falscher Schreibweise erklärt werden. Dann `2 1/4` eingeben; der
   tatsächliche Leerraum und der Schrägstrich müssen eingetippt und
   angenommen werden. Die Prüfaktion muss bei sichtbarer Tastatur
   erreichbar sein, gegebenenfalls durch Scrollen. Beim Wiederöffnen
   bleiben der belegte Versuch und das Ergebnis sichtbar.
5. Mindestens Geräte-/Buildangabe, beobachtete Picker- und
   Tastaturinteraktionen und anonymisierte serverseitige Prüfergebnisse
   festhalten. Keine Zugangsdaten oder Uploads ins Git übernehmen.
   Isolierte Konten und Testmaterial entfernen, das getrennte Testpaket
   deinstallieren. Ohne physische Kameraaufnahme bleibt ein Emulatortest
   ausdrücklich kein Nachweis für das Fotografieren mit einem echten Gerät.

## Beobachteter Emulatorlauf am 08.12.2026

- Android 15/API 35, Pixel-6-Profil, 1080 × 2400, Android-Systemfotoauswahl
  und Gboard. Separater Direct-Debug-Build mit Quellstand `4cf34e97` und dem
  unten dokumentierten QA-Einstieg; keine reguläre Installation ersetzt.
- Aus dem Matheheft die Systemauswahl geöffnet und mit „Zurück“ geschlossen.
  Die Datenbank enthielt weiterhin null Seiten und null Erkennungsaufträge.
  Danach das einzige lokale künstliche Bild gewählt, den Zuschneiderahmen
  bewegt, übernommen und abgegeben. Eine Seite mit Bildprüfsumme und genau
  ein simulierter Erkennungsauftrag waren gespeichert.
- Die Elternbestätigung wurde in diesem Lauf **über eine getrennte
  authentifizierte Elternsitzung an der lokalen API** erledigt, nicht über
  die native Elternoberfläche. Keine Hausaufgaben angelegt. Im Kindzugang
  wurde das Paket bewusst vorbereitet; es war startbereit und hatte noch
  keinen Versuch. Der Lernweg startete erst über „Einheit starten“.
- Die Aufgabenansicht der zweiten Aufgabe zeigt im Emulator die 9
  sichtbar über einem waagerechten Bruchstrich und die 4 darunter.
  Die Lösung ist in der Aufnahme vor dem Absenden nicht sichtbar.
  Das ist getrennt von der Eingabe mit Schrägstrich geprüft; ein
  physisches Gerät und tatsächliche Screenreader-Ausgabe waren nicht Teil
  dieses visuellen Nachweises.
- Die Zifferntastatur übernahm Zähler und Nenner in der ersten Aufgabe.
  In der zweiten wurden `9/4` und danach `2 1/4` einschließlich
  Leerzeichen und Schrägstrich über die sichtbaren Gboard-Tasten eingegeben.
  „Antwort prüfen“ war auch bei sichtbarer Tastatur erreichbar. Die
  Anwendung unterschied richtigen Wert mit falscher Form von der richtigen
  gemischten Zahl. Gespeichert waren genau drei Versuche, inklusive
  Einstiegsaufgabe. Nach dem App-Neustart zeigte die geöffnete Rückmeldung
  erneut „2 und 1 durch 4“ und „Richtig!“.
- Einzelne Emulator-Anfragen zeigten eine Verbindungswarnung, darunter vor
  dem korrekten Absenden und bei der Wiederöffnung. Der gespeicherte Stand
  und der lokale Entwurf waren wieder abrufbar, die zulässige Wiederholung
  legte keinen doppelten Versuch an. Ursache und störungsfreier Durchlauf
  bleiben offen. Es gab keinen externen KI-Aufruf; ein separater
  Rückblickauftrag blieb ungestartet. Testpaket und Weiterleitung entfernt.

## Separater nativer Elternlauf am 08.12.2026

- Quellstand des QA-Builds: `19578a64`. Erneut Android 15/API 35 mit
  frischem Pixel-6-Profil, genau einem künstlichen Foto und abgeschotteter
  lokaler HTTPS-API. Der Kindzugang gab das ausgewählte Foto über die
  App ab. Genau eine Seite und ein simulierter Erkennungsauftrag waren
  gespeichert; in diesem Nachtest wurde nicht erneut zugeschnitten.
- Das Kind wurde regulär abgemeldet. Ein anderes, künstliches
  Elternkonto meldete sich in der App an. Die Heftmeldung verwies auf
  genau diesen Schultag. Der Einstieg über den Heftbereich zeigte die
  ausgewählte Seite und den erkannten Beispieltext. Nach „Stimmt,
  weiter“ zeigte die Oberfläche „1 geprüft“. In der Datenbank stieg die
  Revision einmal; es gab keine Hausaufgaben, keine Pflichtaufträge
  und keine gestartete oder gespeicherte Lernrunde.
- Die Verbindungswarnung ließ sich im Kindzugang beim Öffnen des
  Schultags reproduzieren. „Heutigen Stand prüfen“ öffnete die richtige
  Fotoansicht; die lokale HTTPS-API war parallel erreichbar.
  Auch in der Elternansicht erschienen vor dem erfolgreichen Zugriff
  zeitweise Ladehinweise. Die Zähler des damaligen Builds erfassten den
  Schultag noch unter „sonstige Anfragen“: kein Nachweis einzelner
  fehlerhafter oder nicht eingegangener Aufrufe. Die Ursache bleibt offen.
- Testpaket, Weiterleitung, Emulator und Testdaten wurden entfernt.
  Echte Kamerabilder auf einem physischen Gerät, externe Bilderkennung
  und die Stabilität des Emulator-Testtransports bleiben offen.

## Lesevergleich im empfohlenen Emulator-Portbereich

Ein frisches Android-35-Profil im empfohlenen Emulator-Portbereich zeigte
ebenfalls die Verbindungswarnung, diesmal beim Laden der Heftübersicht.
Ein dortiger Lese-Wiederholungsversuch reichte nicht aus; über „Heute“ →
„Heutige Seiten scannen“ erschien die Fotoauswahl. Der Testserver zählte
genau einen eingegangenen Schultag-Abruf mit abgeschlossener 2xx-Antwort.
Die Fächerabrufe wurden in diesem Lauf noch nicht separat gezählt. Die
Testdatenbank enthielt keine abgegebene Seite und keinen Erkennungsauftrag.
Der andere Port verhinderte das Symptom nicht; weder die Ursache noch
die Stabilität auf einem physischen Gerät ist damit geklärt.

## Abgrenzung beim nächsten Transportvergleich

Nur der separate QA-Einstieg kann für Schultag und Fächerliste die festen
`SchoolQaHttp`-Marken für Beginn, empfangene Antwort-Header und bekannte
Fehlerklassen ausgeben. Die reguläre App verwendet diesen Client nicht.
Nur diese Marken aus dem Geräteprotokoll übernehmen; weder die komplette
Ausgabe noch URLs, Kennungen, Zugangsdaten, Fehlertexte oder Inhalte
speichern. Ein Header belegt nicht den Empfang des Antwortinhalts.
Die getrennten Serverzähler belegen HTTP-Eingang und Übergabe an den
lokalen Server, nicht ob Android die Antwort verarbeitet hat. Der
Testclient wiederholt keine Anfragen und verändert die Antworten nicht.
Für einen weiteren Vergleich unterscheidet der QA-Client eine kleine Liste
exakter Dart-Fehlermeldungen für geschlossene Verbindungen vor vollständigen
Headern. Er speichert auch dann nur den festen Kategorienamen. Ein eigener
Loopback-Test hat diese Zuordnung mit tatsächlich unvollständigen
Antwort-Headern geprüft; das ist kein Nachweis derselben Ursache im
Emulator.

### Beobachtung im instrumentierten Lesetest

Der authentifizierte Referenzabruf vom Testrechner erhielt für Fächerliste
und Schultag jeweils HTTP 200 von derselben isolierten Test-API. Im
Android-Emulator zeigte der erste Fächerabruf die Verbindungswarnung:
Der HTTP-Client meldete vor den Antwort-Headern einen Fehler der Gruppe
„HTTP-Client“. „Erneut laden“ zeigte die Heftübersicht; der Schultag
öffnete die Fotoauswahl. Beide Leseaktionen erhielten 2xx-Header.

Der Testserver zählte je zwei vollständige erfolgreiche Antworten für
Fächerliste und Schultag: eine vom Referenzabruf und eine vom erfolgreichen
Geräteabruf. Ein zusätzlicher Eingang des fehlgeschlagenen Fächerabrufs
war im lokalen HTTP-Dienst nicht sichtbar. Das grenzt den Fehler in dieser
Testumgebung auf den Weg vor der HTTP-Verarbeitung ein, belegt aber weder
die genaue Ursache noch dasselbe Verhalten außerhalb des Emulators.
Kein Foto oder Erkennungsauftrag wurde gespeichert. Keine Live-Änderung.

### Nachtest mit genauerer Fehlergruppe

Zwei Fächerabrufe aus der neuen Android-Testinstallation brachen vor
vollständigen HTTP-Headern ab, der erste beim Öffnen, der zweite nach
„Erneut laden“. Der lokale HTTP-Dienst sah nur den erfolgreichen,
authentifizierten Referenzabruf der Fächerliste vom Testrechner. Der
Schultag-Abruf funktionierte auf beiden Wegen; in Android war „Fotos
auswählen“ verfügbar. Es wurde nichts abgegeben. Das beweist keinen
Serverfehler und klärt nicht, welche Komponente die Verbindung geschlossen
hat. Der Nachtest hat keinen öffentlichen Server angesprochen.

### Vergleich der lokalen Verbindungsdauer am 20.12.2026

Auf dem [Android-15-Emulator der Wochenprüfung](SEVEN_DAY_BROWSER_2026_12_20.md)
liefen zwei getrennte Versuche mit derselben Debug-App, ADB-Weiterleitung
und lokaler HTTPS-Adresse. Für jede Einstellung gab es eine frische
künstliche Familie und eine eigene SQLite-Testdatenbank. Nach der Anmeldung
und bei zwei weiteren Kaltstarts öffnete die Steuerung „Mehr“, wartete
nach Auffinden des Eintrags acht Sekunden und tippte einmal auf „Hefte“.
Es gab keine automatische oder manuelle Wiederholung des Leseaufrufs.

| Uvicorn-Keep-Alive | Abrufe der Fächerliste | Android vor vollständigen Headern abgebrochen | HTTP-Eingänge am Server | Vollständige 2xx-Antworten am Server |
| --- | ---: | ---: | ---: | ---: |
| 5 Sekunden | 3 | 3 | 0 | 0 |
| 180 Sekunden | 3 | 0 | 3 | 3 |

Im zweiten Versuch zeigte die App dreimal „Alle Fächer“. Der
[Testclient](../app/qa/fraction_transport_trace.dart) meldete ausschließlich
feste Kategorien. Die [serverseitige Zählung](../backend/tests/test_fraction_android_fixture.py)
erfasste die HTTP-Eingänge und vollständigen Antworten getrennt. Es
entstanden keine neuen Schultage, Antworten, Aufträge oder Verbrauchseinträge.

Das Ergebnis spricht für einen Zusammenhang mit inaktiven Verbindungen
in diesem Testaufbau. Es unterscheidet den Dart-Client, die ADB-Weiterleitung
und den lokalen Server als mögliche Ursachen nicht. Es erlaubt keine
Aussage über den öffentlichen Caddy-Zugang oder physische Geräte.
Anwendung, Zeitgrenzen im Betrieb und Wiederholungsregeln blieben unverändert.

Im separaten [Heftfoto-Versuch](PRIVATE_NOTEBOOK_PILOT.md) am selben Tag
lag ein lokaler Caddy 2.6.2 zwischen ADB-Weiterleitung und Uvicorn mit
dessen üblicher Verbindungsdauer. Nach der Anmeldung und zwei Kaltstarts
wurde jeweils „Mehr“ geöffnet und vor „Hefte“ mindestens acht Sekunden
gewartet. Dreimal erschien „Alle Fächer“. Der Testserver zählte drei
eingegangene Fächerabrufe und drei vollständige 2xx-Antworten. Bis dahin
entstanden keine Schultage oder Aufträge. Der Caddy verwendete ein
Testzertifikat und einen einzelnen lokalen Reverse-Proxy. Die Beobachtung
gilt für diesen Aufbau. Die Ursache des direkten Verbindungsabbruchs und
das Verhalten des öffentlichen Zugangs sind damit weiter offen.

### Foto-Einstieg bei fehlerhafter Heftübersicht

Der Kindzugang bietet bei einem Transportfehler neben „Erneut laden“
auch „Zu den heutigen Heftfotos“. Fehlende Berechtigungen zeigen den
zusätzlichen Einstieg nicht. Im isolierten Chromium-Test mit dem
Web-Releasebuild und 390 Pixel Breite brach der Test nur den
Fächer-GET ab. Der Link öffnete die Fotoauswahl für dieselbe
Kindidentität. Mit einem vorhandenen Schultag wurde nichts geschrieben.
Ohne Schultag legte der bestehende Fotoassistent wie vorgesehen genau
einen Schultag an. In beiden Fällen blieben Fotoabgabe, Erkennung,
Lernstart und Anbieteraufrufe aus. Diese Webprobe repariert oder
erklärt den Android-Transportfehler nicht.
