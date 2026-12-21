# Android-Updates

Die Download-APK prüft **bei jedem Start und bei jedem erneuten Öffnen aus dem Hintergrund** das öffentliche HTTPS-Release-Manifest. Keine Tagesfrist, keine Anmeldung und keine übermittelte Familienkennung. Eine bereits laufende Prüfung wird gemeinsam verwendet; es gibt keine parallelen Downloads. Fehler verhindern das Lernen nicht. Beim nächsten Öffnen erfolgt eine neue Prüfung.

## Direkte APK

Flavor `direct` lädt eine höhere Version automatisch vom festen Schulpilot-Downloadpfad. HTTPS ohne Weiterleitungen, höchstens 150 MiB, begrenzte Verbindungs-/Lese-/Gesamtdauer. Der Download bleibt im privaten App-Cache. Größe, SHA-256, Paketname, exakter Versionscode, Mindest-Android und derselbe Signierer wie bei der installierten App werden geprüft. Kein Downgrade, kein beliebiger Downloadpfad, kein Zugriff auf Account-Tokens. Abgebrochene Dateien werden verworfen; eine schon vollständig geprüfte Datei kann beim nächsten Start erneut geprüft und verwendet werden.

Nach erfolgreicher Prüfung wird die APK an Androids Installationsoberfläche übergeben. Ab Android 8 muss das Betriebssystem gegebenenfalls einmalig die Installation aus dieser App erlauben. Danach bestätigt der Nutzer das Update. Keine stille Installation und keine Erweiterung der Geräteverwaltung. Ablehnung und „Später“ bleiben möglich; die Lernfolge bleibt serverseitig gespeichert. Ein erneuter Start prüft den Server wieder. Erst der tatsächliche neue Versionscode belegt eine erfolgreiche Installation.

Nur der direkte Flavor enthält `REQUEST_INSTALL_PACKAGES` und den nicht exportierten, auf den Update-Cache beschränkten `FileProvider`. Diese reguläre Direct-APK wird über die Website verteilt.

Ab `1.38.196+351` teilen sich alle Direct-Activities im selben App-Prozess
eine Warteschlange. Wenn Android die Activity neu erstellt, kann die alte
Prüfung trotz Abbruch noch mit der APK oder ihrer Teildatei beschäftigt sein.
Die nächste Prüfung wartet, bis der alte Auftrag den gemeinsamen Cache
freigegeben hat. Jede Activity kann nur ihren eigenen Auftrag abbrechen.
Der Play-Pfad bleibt getrennt.

## Google Play

Flavor `play` enthält weder die APK-Installationsberechtigung noch den direkten Download-/Installationscode. Er prüft bei jedem Start mit Googles `app-update:2.1.0` und verwendet die offizielle unmittelbare In-App-Aktualisierung. Eine begonnene Play-Aktualisierung wird wieder aufgenommen. Auch hier bleibt die Systembestätigung maßgeblich.

Ohne berechtigtes Play-Projekt, veröffentlichte Version und eine über Play installierte Testversion kann keine echte Play-Updatezustellung geprüft werden. Das gebaute AAB allein beweist diese Zustellung nicht. Play-App-Signing und direkte APKs können unterschiedliche Signierer haben; die Verteilungswege nicht durch eine unsignierte oder anders signierte APK vermischen.

## Reproduzierbarer Build

```bash
scripts/build_release.sh
```

Das Skript prüft die fixierte Toolchain und den Quellstand und erzeugt `artifacts/schulpilot-android.apk`, `artifacts/schulpilot-play.aab` und den zugehörigen Release-Nachweis. `scripts/android_manifest.py` berechnet das öffentliche Manifest aus der tatsächlichen Direct-APK. Für jedes neue Update den Versionscode erhöhen. Private Signierschlüssel unverändert außerhalb des Repositorys halten.

## Tatsächliche Prüfung

### Von +353 auf +354 am 22.12.2026

**Galaxy A52 5G mit Android 14.** Beim Kaltstart lud die reguläre App
das Update selbst. Android ließ die Installation aus dieser Quelle
bereits zu. Der Systemdialog für SchuleSchlau wurde einmal bestätigt.
Vor und nach dem Update stimmte der SHA-256-Wert der installierten
`base.apk` mit dem jeweiligen signierten Build überein.

Die gleiche Kinderanmeldung blieb nach dem Update und einem weiteren
Kaltstart aktiv. „Rückmeldung ansehen“ zeigte dieselben Texte und
dieselbe nächste Aktion wie vorher. Der Vergleich lief im Arbeitsspeicher
ohne Bildschirmaufzeichnung. Die Rückmeldung blieb offen. Die App trennte
nun „Heftseite ansehen“ von „Heutige Seiten scannen“. Die erste Aktion
öffnete die gespeicherte Seite. Nach dem Wechsel zum Android-Startbildschirm
und zurück war derselbe App-Prozess aktiv. Beide Aktionen und die
Rückmeldung blieben erreichbar.

Dieser ausdrücklich freigegebene Test erforderte weder neue Antworten
noch eine Fotoabgabe oder eine KI-Anfrage. Er belegt den Erhalt der
sichtbaren Rückmeldung. Ein Verbindungsabbruch beim Absenden wurde
[nur im Labor](SUBJECT_ROUND_COUNTS.md#rückmeldung-nach-gestörter-übertragung-auf-android)
simuliert. Die siebentägige Reise, der Erhalt aller lokalen Entwürfe
und die Play-Zustellung sind auf diesem Telefon weiter offen.

**Getrennter Emulatorlauf.** Ein frischer Pixel-6-Emulator erhielt
zunächst die signierte +353 über ADB. Der [Update-Test](../qa/android_update.py)
beobachtete die automatische Prüfung, den Download und das reguläre
Android-Update auf +354. Die installierte APK stimmte mit dem
[veröffentlichten Build](STATUS.md) überein. Drei weitere Prüfungen
bestätigten die aktuelle Version bei Kaltstart und Hintergrundrückkehr.
Dieser Lauf verwendete keine Anmeldung. Android 15 mit API 35,
Google APIs x86_64, 1080 × 2400 Pixel und 420 dpi liefen mit Emulator
37.2.13.0 und Image-Revision 9. Die Vorgabe nennt 37.2.12 und Revision 7.

### Von +352 auf +353 am 21.12.2026

Ein frischer Pixel-6-Emulator erhielt zunächst die signierte +352 über
ADB. Beim Start ermittelte die App die neue Version über das öffentliche
Manifest, lud die APK und prüfte sie selbst. Der [Update-Test](../qa/android_update.py)
bestätigte die Installationsquelle und das Update über die Android-Dialoge.
Der Paketmanager meldete anschließend `1.38.198` mit Versionscode 353.
Der SHA-256-Wert der installierten `base.apk` stimmte mit dem
[öffentlichen Download und dem lokalen Build](STATUS.md) überein.
Drei weitere Prüfungen bei Kaltstart und Rückkehr in den Vordergrund
bestätigten die aktuelle Version. Es gab keinen Downgrade.

Geprüft wurde ohne Anmeldung unter Android 15 mit API 35, Google APIs
x86_64, 1080 × 2400 Pixeln und 420 dpi. Lokal verfügbar waren Emulator
37.2.13.0 und Image-Revision 9. Die Vorgabe für die reproduzierbare
Umgebung nennt 37.2.12 und Revision 7. Physisches Gerät und Play-Update
stehen aus.

### Von +351 auf +352 am 21.12.2026

Ein frischer Pixel-6-Emulator mit Android 15, API 35, 1080 × 2400
Pixeln und 420 dpi erhielt die signierte +351 als Ausgangsversion.
Die App prüfte und lud die öffentliche +352. Nach Freigabe der
Installationsquelle und Bestätigung im Android-Dialog meldete der
Paketmanager `1.38.197` mit Versionscode 352. Das Upgrade selbst lief
über den Android-Installer. Die installierte Datei hatte den
[SHA-256-Wert des öffentlichen Downloads](STATUS.md).

Der Lauf von `--upgrade` meldete nach dem Versionswechsel einen
Zeitablauf beim Versuch, die aktuelle Version erneut zu prüfen.
Im Vordergrund war noch der Erfolgsdialog des Installers. Nach dem
gesonderten Klick auf „Open“ erschien die App und bestätigte die
aktuelle Version. `--check-starts --expected-version-code 352` bestand
anschließend mit drei Prüfungen. Hier wurden weder ein angemeldetes
Konto noch ein physisches Gerät verwendet.

Beim zweiten Versuch auf einem weiteren frischen Emulator bestand
[`--upgrade`](../qa/android_update.py) ohne Eingriff. Der Treiber
merkt sich vor der Bestätigung, wie oft die App ihre Version bereits
als aktuell gemeldet hat. Nach dem Versionswechsel wartet er bis zu
45 Sekunden auf eine neue Meldung. Er betätigt höchstens einmal eine
aktive Schaltfläche im Android-Installer. Bei „Fertig“ startet er die App
einmal selbst. Ein verspätetes „Öffnen“ kann er dadurch abwarten.

Die signierte +351 lud die öffentliche +352. Die Bestätigung der
Installationsquelle und das eigentliche Update liefen über Android.
Der SHA-256-Wert der installierten `base.apk` stimmte erneut mit dem
Release überein. Kaltstart, Rückkehr aus dem Hintergrund und ein
weiterer Launcher-Aufruf bestanden. Beide Testgeräte wurden danach
entfernt. Der Erhalt einer angemeldeten Sitzung bleibt separat zu prüfen.

### Frühere Versionswechsel

Am 20.12.2026 wurde auf einem isolierten Android-15-Emulator (API 35)
die signierte Direct-APK `1.38.189+344` als Ausgangsversion installiert.
Während der Aktualisierung auf `1.38.195+350` wurde die Activity im selben
Prozess neu erstellt. Die zweite Prüfung begann vor dem Ende der ersten.
Android konnte das ZIP-Ende von `download.part` nicht lesen. Beide
Prüfungen scheiterten. Beim erneuten Öffnen gelang das Update mit
Android-Bestätigung. Versionscode und SHA-256 der installierten APK
stimmten mit dem öffentlichen Manifest überein. Bei Kaltstart und
Hintergrundrückkehr meldete die App die aktuelle Version.
Der Versuch lief ohne Konto auf einem Emulator.

Der [Regressionstest](../app/android/app/src/testDirect/kotlin/de/dorfspy/schulpilot/DirectUpdateTaskTest.kt)
hält die Bereinigung der alten Teildatei gezielt an. Bei getrennten
Executors konnte der zweite Auftrag bereits dieselbe Datei überschreiben.
Mit der gemeinsamen Warteschlange bleibt der neue Inhalt erhalten.
Ein zweiter Test bricht eine wartende Activity ab und prüft, dass die
vorherige und die nächste Prüfung weiterlaufen. Die Tests simulieren
den Dateizugriff. Das beobachtete Update auf +350 lief noch mit dem
alten Updater.

Für den Stand +351 bestanden lokal alle 14 Direct-Unit-Tests.
Auf demselben Emulator prüfte das getrennte Testpaket zweimal die
native Validierung einschließlich des abgefangenen Installeraufrufs.
Beide Läufe entfernten die Testpakete. Die reguläre APK blieb installiert.

Am 21.12.2026 hat die installierte +350 auf demselben isolierten
Pixel-6-Emulator die neue APK von der öffentlichen Quelle geprüft. Nach
Bestätigung im Android-Dialog erschien „App installed“. Der Versionscode
war 351. Die Prüfsumme der installierten `base.apk` entsprach dem
[vollständigen Download](STATUS.md). Die Installation aus dieser Quelle
war im Emulator bereits erlaubt.

Nach dem Öffnen der App, einem erzwungenen Kaltstart und der Rückkehr
aus dem Hintergrund meldete der Updater jeweils die aktuelle Version.
Bei der Rückkehr war der Launcher zuvor im Vordergrund und der Prozess
blieb derselbe. Der [Prüftreiber](../qa/android_update.py) bestand
zusätzlich mit `--check-starts --expected-version-code 351` einschließlich
eines weiteren Launcher-Aufrufs. Die Startmeldung im Log steht vor der
Prüfung auf einen laufenden Auftrag. Ihre Anzahl misst keine HTTP-Aufrufe.

Den Download auf +351 führte noch der Updater von +350 aus. Die neue
Warteschlange wurde durch die Kotlin-Tests und die Startprüfungen auf
+351 geprüft. Den späteren Download aus +351 beschreibt der
[Versuch mit +352](#von-351-auf-352-am-21122026). Ein Kontowechsel,
der Erhalt von Anmeldedaten und ein physisches Gerät waren hier
kein Teil der Prüfung.

Der native Prüftreiber `qa/android_update.py` verwendet ausschließlich den eigenen Emulator und zwei tatsächlich signierte Versionen. Er prüft neue Startabrufe und den echten Installationsdialog samt Versionswechsel. `--check-starts` prüft auf der installierten aktuellen Version Kaltstart, Hintergrundrückkehr und einen weiteren Launcher-Aufruf. Ergebnis und verbleibende Grenzen in [STATUS.md](STATUS.md).

Für die lokale Negativprüfung installiert `qa/android_update_validation.py` ausschließlich eine gesonderte Debug-App mit der Kennung `de.dorfspy.schulpilot.updateprobe` und ihre Instrumentierung auf einem ausdrücklich angegebenen Emulator. Sie erstellt künstliche APKs und prüft die native Direct-Validierung für passende Dateien und Abweichungen bei Größe, Hash, Paket, Signatur, Version und Mindest-Android. Die Übergabe an den Installer wird in einer Test-Activity abgefangen; hierdurch wird keine Installation ausgelöst. Beide Testpakete werden anschließend entfernt. Die Prüfung benötigt die bereits lokal vorbereitete, fixierte Flutter-/Android-Toolchain:

```bash
cd app
flutter pub get --offline --enforce-lockfile
cd android
./gradlew --offline testDirectDebugUnitTest assembleDirectDebug assembleDirectDebugAndroidTest -PsyntheticUpdateProbe
cd ../..
python3 qa/android_update_validation.py --serial emulator-5580 \
  --app app/build/app/outputs/apk/direct/debug/app-direct-debug.apk \
  --test app/build/app/outputs/apk/androidTest/direct/debug/app-direct-debug-androidTest.apk
```

Der separate Lesetest `qa/android_play_update_evidence.py --release-root <Release-Checkout>` verifiziert den signierten Release-Nachweis, das Play-Bundle, sein Manifest und Anhaltspunkte für den Play-Updatepfad im zugehörigen R8-Mapping und DEX. Das Mapping ist nicht selbst Teil des signierten Nachweises. Die Prüfung ersetzt weder einen Play-Upload noch einen tatsächlichen über Google Play ausgelieferten Updatevorgang.
