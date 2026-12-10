# Android-Updateprüfung vom 05.11.2026

Die folgenden Prüfungen betreffen den eigenen Emulator `emulator-5580`, API 36. Es wurden keine echten Kinderkonten oder privaten Lerninhalte verwendet. Die isolierte Instrumentierung erstellt nur künstliche APKs und verwendet keinen Produktionssignierschlüssel.

## Ungültige Direct-Downloads

Der Direct-Updater wurde in der gesonderten Debug-App `de.dorfspy.schulpilot.updateprobe` ausgeführt. Eine korrekt signierte künstliche neuere APK wurde angenommen und erzeugte genau einen abgefangenen Installer-Intent mit privater Content-URI und Leseberechtigung. Abweichende Größe, SHA-256, Paketkennung, Signatur und Versionsangabe sowie ein Downgrade und eine auf dem Emulator nicht unterstützte Mindestversion wurden zurückgewiesen. Für jede ungültige Datei wurde zusätzlich geprüft, dass der echte Installationsaufruf keinen Installer-Intent auslöst. Die Android-Installeroberfläche wurde für diese künstlichen Dateien nicht gestartet. Beide Testpakete wurden anschließend entfernt; das reguläre App-Paket blieb vorhanden.

Der maschinenlesbare Beleg steht unter [android-update-validation-2026-11-05.json](evidence/android-update-validation-2026-11-05.json). Der Test belegt die native Validierung der erzeugten Debug-App; die erfasste lokale Quelldatei ist keine signierte Build-Attestierung. Der produktive Download- und Bestätigungsweg ist davon getrennt zu prüfen.

## Regulärer Direct-Updateweg

Nach der Aktivierung des öffentlichen Releases `1.38.94+249` aktualisierte sich auf demselben Emulator die zuvor installierte signierte Direct-App von Version `244` auf `249`: Der App-Updater rief das feste HTTPS-Manifest ab, lud die APK herunter und öffnete nach erfolgreicher Prüfung die Android-Installationsbestätigung. Die Installation wurde im Android-Dialog bestätigt; `adb install` wurde für dieses Update nicht verwendet. Anschließend zeigten Kaltstart, Rückkehr aus dem Hintergrund und ein zusätzlicher Launcher-Aufruf jeweils eine erneute Prüfung des aktuellen Versionsstands. Die maschinenlesbaren Ergebnisse stehen in [android-direct-release-update-2026-11-05.json](evidence/android-direct-release-update-2026-11-05.json).

Dieser Durchlauf prüfte den Versionswechsel und Startmechanismus ohne angemeldetes Testkonto. Er beweist daher für diesen konkreten Versionswechsel nicht den Erhalt einer Anmeldung oder privater Daten.

Ein weiterer Durchlauf am selben Tag prüfte nach Veröffentlichung von `1.38.95+250` ein eigens erzeugtes künstliches Kind: Auf `+249` wurde es regulär angemeldet, der Android-Installationsdialog für `+250` bestätigt und anschließend die Kinderoberfläche ohne erneute Anmeldung geöffnet. Die bei der Anmeldung neu entstandene Kindersitzung blieb laut Eltern-API nach dem Update aktiv. Die vom Client verwendete Sitzungs-ID wurde nicht aus dem Gerät ausgelesen. ID und Inhalt einer künstlichen Materialseite waren laut Eltern-API vor und nach dem Update gleich; die Materialseite wurde nicht zusätzlich auf beiden App-Versionen geöffnet. Keine echten Kinderkonten waren beteiligt. Der ausgeführte Pfad forderte keine KI-Verarbeitung an; eine gesonderte Providerbilanz wurde dabei nicht gemessen. Der eigene Testhaushalt, die temporären Zugangsdaten, Screenshots und die Appdaten des dedizierten Emulator-Testkontos wurden anschließend entfernt. Der [historische Testbeleg](evidence/android-direct-update-session-2026-11-05.json) enthält keine Kontodaten; sein ursprüngliches Feld `external_ai_calls` gibt die Absicht des Testpfads wieder und ist keine gemessene Providerbilanz.

Der Ablauf kann bei einem **künftigen**, bereits veröffentlichten höheren Direct-Release auf einem dedizierten Emulator mit dem angepassten Treiber `qa/android_update_session.py --from-code <alt> --to-code <neu> --clear-dedicated-emulator-app-data` wiederholt werden. Zuvor muss die niedrigere signierte Version installiert und ihre nicht angemeldete Anmeldemaske sichtbar sein; einen bereits geöffneten Installationsdialog erst abbrechen. Der Treiber erzeugt ausschließlich einen neuen Demohaushalt und entfernt danach dessen Daten und die Emulator-Appdaten. Die Gerätebereinigung muss ausdrücklich bestätigt und ihr Erfolg von Android gemeldet werden. Bei unbekanntem Erstellungsergebnis oder einem Bereinigungsfehler bleibt eine private Recovery-Datei zur Prüfung liegen. Der Treiber benötigt die Python-Abhängigkeiten von `qa/android_smoke.py`. Die verallgemeinerten Versionsargumente und zusätzlichen Schutzprüfungen wurden nach dem dokumentierten einmaligen Durchlauf ergänzt und mit Offline-Mocks geprüft; der historische Versionswechsel ist daher mit dem damaligen lokalen Treiber, nicht mit der nachträglich verallgemeinerten Fassung, ausgeführt worden.

Während dieses Tests darf kein Deployment parallel laufen. Die installierte App ruft das öffentliche Manifest nach den Vorprüfungen des Treibers selbst ab; eine atomare Festschreibung der Zielversion über den gesamten Vorgang findet nicht statt.

Ein weiterer Durchlauf führte die signierte Direct-App von `+250` nach `+251`. Ein ausschließlich für den Test erstelltes künstliches Kind öffnete vorher in der APK über „Heftfotos fortsetzen“ und „Text öffnen“ seine synthetische Bruch-Beispielseite. Nach regulärem HTTPS-Download und bestätigtem Android-Installationsdialog erschien die Kinderoberfläche ohne erneute Anmeldung. Dieselbe Beispielseite wurde erneut geöffnet; der zugängliche Seitentext stimmte zeichenweise überein (357 Zeichen; Hashvergleich). Der Testhaushalt wurde danach gelöscht; Android bestätigte das Löschen der Emulator-Appdaten, private Testdateien und temporäre Screenshots wurden entfernt. Der [Ergebnisbeleg](evidence/android-direct-update-visible-material-2026-11-05.json) ist aus dem beobachteten Ergebnis manuell zusammengestellt.

**Abgleich mit der Roadmap:** Direct-Kaltstart und Wiederaufnahme, ein echtes bestätigtes Update mit erhaltener Anmeldung und Beispielseite, die Ablehnung abweichender Dateien im nativen Prüfer sowie das getrennte Play-Bundle sind für den beschriebenen Umfang belegt. Das Beispiel war eine synthetische Textseite ohne Foto; der Textvergleich nutzte den Android-Zugänglichkeitsbaum, keinen Pixelvergleich. Daraus folgen keine Aussagen über den Erhalt jedes Datentyps, eine physische Geräteprüfung oder eine Play-Zustellung. Die Client-Sitzungs-ID wurde nicht unabhängig ausgelesen.

## Play-Bundle

Der Release-Nachweis für Commit `977c0d2846536b2b420490758b1d0a64fed8ac11` und Version `1.38.94+249` wurde gegen das gebaute Bundle geprüft. `bundletool validate` und `jarsigner -verify` waren erfolgreich; letzteres meldete die selbstsignierte Zertifikatskette und den fehlenden Zeitstempel. Das Manifest enthält keine Berechtigung `REQUEST_INSTALL_PACKAGES`. Das korrespondierende R8-Mapping weist auf den Play-Update-Manager; das DEX enthält die zugeordnete Klasse mit passender Mapping-ID und nicht die geprüften Direct-Downloadmarker. Das Mapping ist selbst nicht durch den Release-Nachweis signiert; die DEX-Prüfung ist daher ein zusätzlicher, kein eigenständig vollständig attestierter Codepfadbeleg.

Der maschinenlesbare Beleg steht unter [android-play-update-2026-11-05.json](evidence/android-play-update-2026-11-05.json). Es fand kein Play-Upload und keine Play-Zustellung statt; aus dem Bundle ergibt sich kein Nachweis dafür.

## Teilnachweis auf einem physischen Galaxy (10.12.2026)

Auf einem Galaxy A52 5G mit Android 14 lief die signierte Direct-APK
`1.38.185+340`. Nach einem Kaltstart sowie nach Rückkehr von der
Android-Startseite in den unveränderten App-Prozess meldete die native
Aktualisierung jeweils, dass die installierte Version aktuell ist. Das
öffentliche Stable-Manifest meldete unabhängig davon ebenfalls Version 340.
Es wurde kein Update installiert. Versionswechsel und Erhalt von Anmeldung
oder Entwürfen über ein Update bleiben auf dem physischen Gerät ungeprüft.

Für die Geräteprobe eine bereits geplante höhere signierte Direct-Version
verwenden, das reguläre Android-Installationsfenster bestätigen und danach
Versionscode und den zuvor dokumentierten künstlichen Testzustand prüfen.
Kein Downgrade, keine Deinstallation und kein Zurücksetzen der Appdaten
auf einem bereitgestellten Gerät. Der Emulator-Treiber oben ist dafür
nicht unverändert geeignet.
