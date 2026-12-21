# P0: Wiederherstellung, Deployment und Rückweg

**Prüfdatum:** 06.12.2026 · **Ausführung:** lokale technische Abnahme ·
**Quellstand:** `7ca93aa4b50b82e0d82199aeed92a8e5421b518c`.

Die folgenden aktuellen Prüfungen verwenden temporäre Testverzeichnisse,
künstliche Releases und, wo genannt, simulierte Dienste. Kein Zugriff auf die
Produktionsdatenbank, keine Kopie produktiver Sicherungen, kein Deployment
und kein produktiver Rückweg wurden für diesen Bericht ausgeführt.

## Rückkehr und erneute Aktivierung von +354 am 22.12.2026

Die signierten Builds aus `5526e2f3` und `a041a4b4` liefen zwischen
dem 21. und 22.12. in drei frischen Ubuntu-24.04-Gästen mit KVM.
Jeder Gast verwendete ein eigenes Laufwerk, künstliche Daten,
PostgreSQL 16 mit Schema `0077`, Caddy, API und Worker. Die
[Uhr des Gasts](#grenzen-der-probe) war vor jedem Wechsel synchronisiert.
Die Gäste hatten keine Netzwerkkarte. Bei einem früheren Anlauf endete
die Steuerung in der ersten Phase. Dieser Lauf zählt nicht mit.

| Stand je Gast | Größe der APK in Bytes | Erhaltene Runden | Löschungen im Journal | Bereinigung der Restore-Umgebungen |
| --- | ---: | ---: | ---: | --- |
| +353 | 142.724.028 | 2 | 1 | erfolgreich |
| +354 | 142.724.032 | 3 | 2 | erfolgreich |
| Zurück auf +353 | 142.724.028 | 4 | 3 | sicher angehalten |
| Erneut auf +354 | 142.724.032 | 5 | 4 | erfolgreich |

In allen zwölf Phasen stimmten die über HTTPS geladenen APKs, Webbuilds
und Manifeste mit den geprüften Quellen überein. Der Kinderzugang konnte
die Runden wieder öffnen. Anonyme Anfragen erhielten HTTP 401. Nach
jeder verschlüsselten Sicherung löschte der Test eine weitere künstliche
Heftseite über HTTPS. Das aktuelle authentifizierte Journal entfernte bei
der Wiederherstellung in eine eigene Datenbank jeweils das noch in der
Sicherung vorhandene gelöschte Bild. Ein weiteres Bild blieb abrufbar.

Beim Rückwechsel lief die Restore-Umgebung weiterhin auf +354. Die
Bereinigung hielt an und der Monitor meldete zusätzlich
`restore_runtime_retention_failed`. Nach erneuter Aktivierung von +354
blieb nur die durchgehende Warnung
`restore_journal_completeness_unverified`. Die Bereinigung nach einem
Rückwechsel, ein unabhängiger Wiederherstellungsort und die vollständige
Löschhistorie bleiben offen.

## Rückkehr und erneute Aktivierung von +353 am 21.12.2026

Drei vollständige Proben in frischen Ubuntu-24.04-Gästen mit KVM
verwendeten die Builds aus `93307f9b` und `5526e2f3`. Jeder Gast
arbeitete mit einem eigenen Laufwerk, künstlichen Daten und ohne
Netzwerkkarte. [Die Uhr des Gasts](#grenzen-der-probe)
war vor jedem Wechsel synchronisiert. Die Gäste nutzten PostgreSQL 16
mit Schema `0077`, Caddy, API und Worker. Die erste Probe gelang.
Zwei weitere Anläufe endeten bereits bei der lokalen Paketinstallation.
Die Ursache blieb offen. Mit getrennter Konsolenausgabe gelangen die
letzten beiden vollständigen Proben.

| Stand je Gast | Größe der APK in Bytes | Erhaltene Runden | Löschungen im Journal | Bereinigung der Restore-Umgebungen |
| --- | ---: | ---: | ---: | --- |
| +352 | 142.707.644 | 2 | 1 | erfolgreich |
| +353 | 142.724.028 | 3 | 2 | erfolgreich |
| Zurück auf +352 | 142.707.644 | 4 | 3 | sicher angehalten |
| Erneut auf +353 | 142.724.028 | 5 | 4 | erfolgreich |

In allen zwölf Phasen stimmten Quellstand, Webversion, Manifest und
SHA-256-Wert der über HTTPS geladenen Direct-APK. Das angemeldete
Testkonto konnte die erhaltenen Runden öffnen. Anonyme Zugriffe
scheiterten mit HTTP 401. Nach jeder verschlüsselten Sicherung löschte
das Testkonto eine weitere künstliche Heftseite über HTTPS. Bei der
Wiederherstellung in eine eigene Datenbank entfernte das aktuelle
authentifizierte Löschjournal jeweils genau das eine noch im Archiv
vorhandene gelöschte Bild. Ein weiteres Bild blieb abrufbar.

Bei der Rückkehr auf +352 blieb die Restore-Umgebung auf +353. Der
Monitor meldete dann zusätzlich `restore_runtime_retention_failed`.
Nach erneuter Aktivierung von +353 blieb nur die in allen Phasen
beobachtete Warnung `restore_journal_completeness_unverified`.
Die Gäste hatten keinen externen Netzanschluss. Der Systemdienst,
der darauf wartete, lief in die Zeitgrenze. Die Prüfungen zeigen
den Rückweg für dieses Versionspaar auf demselben Datenbankschema.
Die vollständige Löschhistorie und die Wiederherstellung an einem
unabhängigen Standort bleiben offen.

## Rückkehr und erneute Aktivierung von +352 am 21.12.2026

Codex prüfte die Versionen `6bf28301` und `93307f9b` in drei voneinander
getrennten Ubuntu-24.04-Gästen mit QEMU und KVM. Jeder Gast nutzte nur
Loopback, eine eigene Datenbank, künstliche Konten und ein neues
Arbeitslaufwerk. Die Webdateien und APKs stammten aus den signierten
Builds. Der Kandidat hatte im Gast eine eigene Release-ID.

| Reihenfolge je Gast | SHA-256 der ausgelieferten APK, Anfang | Erhaltene Runden | Prüfung der Restore-Umgebungen |
| --- | --- | ---: | --- |
| 1.38.196+351 | `98c0a7d75f433c17` | 1 | erfolgreich |
| 1.38.197+352 | `18ff8acc3f935866` | 2 | erfolgreich |
| Zurück auf +351 | `98c0a7d75f433c17` | 3 | Bereinigung verweigert |
| Erneut auf +352 | `18ff8acc3f935866` | 4 | erfolgreich |

Beide APKs hatten 142.707.644 Bytes. Bei allen zwölf HTTPS-Abrufen
stimmten jeweils der vollständige SHA-256-Wert, die Webversion, das
Manifest und der Quellstand. Für die Runden prüfte der Gast den
angemeldeten Zugriff und die Ablehnung anonymer Anfragen mit HTTP 401.
Alle Phasen liefen auf Schema `0077`.

Beim Rückwechsel blieb die neuere Restore-Umgebung aktiv.
`prune_restore_runtimes.py --apply` verweigerte in allen drei Gästen
mit Exit 2 die abweichende Quelle. Beide Umgebungen blieben erhalten
und die Release-Sperre war frei. Nach erneuter Aktivierung von +352
bestand die Prüfung des Bereinigungsdienstes ohne Löschkandidaten.

Die Gäste hatten keine bestätigte Zeitsynchronisation. In jeder Phase
verwies das Journal der Backup-Bereinigung auf den fehlenden
Restore-Bericht. Die Netzwerkwartezeit lief ab und der Monitor meldete
`backup_stale`, `restore_rehearsal_missing` und `disk_space`. Die Probe
belegt den Versionswechsel mit künstlichen Daten. Zur gesonderten
Wiederherstellungsprüfung der Installation siehe [STATUS.md](STATUS.md).

## Rückkehr und erneute Aktivierung von +351 am 21.12.2026

Drei vollständige Läufe in getrennten Ubuntu-24.04-Gästen verwendeten die
Webdateien und signierten Direct-APKs aus `92754e92` und `6bf28301`. Der
erste Stand entsprach der öffentlichen Version vor der Freigabe. Für den
zweiten Stand hatte der Gast eine eigene Release-ID. Alle Läufe prüften
die ersten drei Schritte, der dritte Lauf zusätzlich den vierten.

| Phase | Direct-APK in Bytes | Erhaltene Runden | Probelauf für die Restore-Umgebungen |
| --- | ---: | ---: | --- |
| 1.38.195+350 | 142.707.640 | 1 | erfolgreich |
| 1.38.196+351 | 142.707.644 | 2 | erfolgreich |
| Zurück auf +350 | 142.707.640 | 3 | abweichende Quelle abgewiesen |
| Erneut auf +351 | 142.707.644 | 4 | erfolgreich, kein Löschkandidat |

In jeder Phase blieb das Schema bei `0077`. Über HTTPS auf Loopback wurden
Web-Einstieg, Skripte, Version, Manifest und vollständiger APK-Download
abgeglichen. Die regulären API- und Worker-Dienste liefen aus dem jeweiligen
Release. Alle künstlichen Runden waren angemeldet erreichbar und anonym
gesperrt. Der Aktivierer lief mit unveränderter Startfrist.

Nach dem kompatiblen Rückwechsel blieb die neuere Restore-Umgebung aktiv.
Im dritten Gast verweigerte auch `prune_restore_runtimes.py --apply` die
abweichende Quelle mit Exit 2. Beide Umgebungen blieben erhalten und die
Release-Sperre war frei. Nach erneuter Aktivierung des bereits geprüften
+351-Stands ohne Rollback-Option stimmten Anwendung und Restore-Umgebung
wieder überein. Erst der anschließende Start von
`schulpilot-restore-retention.service` bestätigte die erfolgreiche Prüfung
des Dienstes. Das ist kein allgemeiner Nachweis für eine sichere
Bereinigung während eines Rückwechsels.

Die Gäste hatten nur Loopback und keine bestätigte Zeitsynchronisation.
In zwei Gästen bestätigte das Dienstjournal den fehlenden Restore-Bericht
als Grund für den Stopp der **Backup**-Bereinigung. Die Netzwerkwartezeit
lief ab. Der Monitor meldete `backup_stale`, `restore_rehearsal_missing`
und `disk_space`. Zwei weitere Starts endeten bereits beim Einrichten des
Gasts. Alle Versuche verwendeten temporäre Gaststeuerung und künstliche
Daten. Die getrennte technische Wiederherstellungsprobe auf dem Server
ist im [Produktionsstand](STATUS.md) dokumentiert.

## Rückwegprobe mit dem Live-Versionspaar am 20.12.2026

Zwei getrennte Ubuntu-24.04-Gäste unter QEMU 8.2.2 mit KVM durchliefen
jeweils den gesamten Wechsel. Die Release-Kennungen stimmten mit den
am 20.12. gelesenen Verweisen der Installation überein. Alle Schreibvorgänge
fanden im jeweiligen Gast mit einer neuen künstlichen Familie statt.

| Phase in beiden Gästen | Release | Schema | Erhaltene Worker-Runden |
| --- | --- | --- | ---: |
| 1.38.194+349 | `20261219T123855Z-b9edca11` | 0077 | 1 |
| 1.38.195+350 | `20261220T053404Z-92754e9` | 0077 | 2 |
| Rückkehr auf 1.38.194+349 | `20261219T123855Z-b9edca11` | 0077 | 3 |

Die Gäste hatten je eine leere 12-GiB-Testplatte, nur Loopback und
keine Hostfreigaben. Die Startmedien, Ubuntu-Pakete und Python-Abhängigkeiten
wurden vor dem Einsatz anhand der vorhandenen Prüfsummen abgeglichen.
Der Aufbau verwendete die Backend- und Dienstdateien aus den beiden
[Quellständen](SOURCES.md) und den Aktivierer der neueren Version mit
unveränderter Startfrist. Caddy verwendete lokale Testnamen und ein
Testzertifikat. Die Weboberfläche bestand aus einem statischen Prüftext.

Nach jeder Aktivierung stimmten Release-ID, Quellcommit und die
Arbeitsverzeichnisse von API und Worker. Der Worker verarbeitete je einen
neuen künstlichen Auftrag genau einmal. Über HTTPS konnte das angemeldete
Kind alle bis dahin gespeicherten Runden öffnen. Ohne Anmeldung antworteten
die privaten Routen mit HTTP 401. Die Änderung an einer früheren Runde
blieb nach der Rückkehr erhalten. Der getrennte Restore-Reader blieb auf
dem neueren Stand. Beide Gastläufe endeten mit Exit 0.

Der erste Gast meldete zusätzlich fehlgeschlagene Dienststarts. Im zweiten
Gast zeigte der Dienstabgleich in allen drei Phasen einen fehlgeschlagenen
Monitorlauf mit den zuletzt gemeldeten Warnungen `backup_stale`,
`restore_rehearsal_missing` und `disk_space`. Die Funktionsprüfung von
API, Worker und Caddy bestand. Ein fehlerfreier Timerbetrieb bleibt offen.

Der Test belegt den kompatiblen Rückweg bei gleichbleibendem Schema.
Die Gaststeuerung war temporär. Produktive Zertifikate, öffentliche Web-
und APK-Artefakte, echte Offsite-Kopien und die historische Vollständigkeit
des Löschjournals waren außerhalb der Prüfung.

### Nachprüfung mit den ausgelieferten Dateien am 20.12.2026

Zwei weitere erfolgreiche Funktionsläufe auf Ubuntu 24.04 mit KVM nutzten die
Webdateien, das öffentliche Android-Manifest und die Direct-APK der
beiden Releases. Die APK-Prüfung auf dem Testrechner bestätigte den
erwarteten Signierer, das Paket und die Version. Die Prüfsummen für
den Webordner, die Verzeichnisse `backend`, `deploy`, `workers` und die
Toolchain stimmten mit dem signierten Nachweis in der jeweiligen APK
überein. Im Gast liefen die API und der normale Lernworker. Die
Anbieterumgebung wurde nicht installiert.

| HTTPS im Gast | Direct-APK in Bytes | Erhaltene Runden | Bereinigung im zweiten Lauf |
| --- | ---: | ---: | --- |
| 1.38.194+349 | 142.707.644 | 1 | Probelauf erfolgreich |
| 1.38.195+350 | 142.707.640 | 2 | Probelauf erfolgreich |
| Rückkehr auf 1.38.194+349 | 142.707.644 | 3 | Abweichende Restore-Quelle erkannt |

Der lokale Caddy lieferte für den Direktlink den erwarteten Web-Einstieg.
Die abgerufenen Dateien `main.dart.js`, `flutter_bootstrap.js` und
`version.json` entsprachen dem jeweiligen Webordner. Die API meldete
den korrekten Commit, die Release-ID und die zum Web-Build passende
APK-Version. Der vollständige Download über die im Gast konfigurierte
HTTPS-Adresse stimmte in Größe und SHA-256 mit dem Manifest überein.
Der echte Aktivierer behielt seine normale Startfrist. Nach jeder Phase
waren die bisherigen künstlichen Runden angemeldet erreichbar und anonym
gesperrt. Beide Funktionsläufe endeten erfolgreich.

Im ersten Lauf war nur die neuere unabhängige Restore-Umgebung vorhanden.
Der Bereinigungsdienst meldete einen Fehler. Im zweiten Lauf war für
beide Releases eine eigene Umgebung installiert. Nach dem Rückwechsel
blieb der neuere Restore-Reader aktiv, wie für den kompatiblen Rückweg
vorgesehen. Der schreibfreie Probelauf von `prune_restore_runtimes.py`
prüfte gegen den wieder aktiven älteren Quellstand und lehnte die
Abweichung ausdrücklich ab. Ein Datenbank-Downgrade und eine Änderung
der Schutzprüfung fanden nicht statt. Die [Betriebsanleitung](OPERATIONS.md)
benennt die Nacharbeit für diesen Fall.

Weitere Vorversuche endeten vor dem vollständigen Nachweis, unter anderem
während des Gastaufbaus und durch Abbruch der lokalen Steuerung.
Der erfolgreiche zweite Gast hatte wie vorgesehen nur Loopback.
Netzwerkwartezeit und Betriebsmonitor meldeten Fehler. Für den Monitor
blieben die drei oben genannten Warnungen bestehen. Ohne bestätigte
Zeitsynchronisation wurde im Gast kein Restore-Lauf als erfolgreich
gewertet. Für die Dateien fand kein Wechsel auf dem Produktionsserver
statt. Die Aktivierung der nächsten Version erfordert eine eigene Probe.

## Nachprüfung am 07.12.2026

Auf `8afb9adc` bestand der lokale Wechsel alt → neu → alt erneut mit
echter API, echtem Worker, Caddy über Loopback, temporären
systemd-Benutzereinheiten und isoliertem PostgreSQL. Die künstlichen
Lernrunden blieben lesbar; die anonyme Gegenprobe blieb gesperrt. Der
vollständige lokale PostgreSQL-Prüfblock bestätigte 153 eindeutige Fälle,
darunter den neuen Nur-Lese-Test für das Löschjournal. Das sind keine
Nachweise für den echten Installer, produktive Systemdienste oder eine
lückenlose Journalhistorie.

Die Operationsprüfung nimmt zusätzlich die gezielten Fehlerfälle des
Aktivierers und die Auswahl der Wiederherstellungs-Runtime auf. Sie
prüfen unter anderem, dass ein fehlgeschlagener Wechsel die Schreibdienste
nicht erneut startet und ein vermeintlich passender, aber unvollständiger
Lesestand abgewiesen wird. Diese Fälle verwenden simulierte Dienste.

Ein zusätzlicher Gegenversuch auf dem isolierten PostgreSQL-Cluster
belegt die Grenze der Dienstprüfung: Die simulierte Statusausgabe meldet
API und Worker als inaktiv, während eine unabhängige Verbindung in eine
künstliche Tabelle schreibt, ohne abzuschließen. Die Datenbankprobe sieht
die offene Transaktion, nach Rücknahme nur noch die untätige Verbindung
und nach deren Ende keine fremde Sitzung mehr. Sie liest dafür nur
Summen, keine SQL-Texte. Der separate Prüflauf aktiviert vorbereitete
Transaktionen nur im isolierten Cluster. Eine vorbereitete Schreibtransaktion
bleibt nach Schließen ihrer Verbindung nur noch in `pg_prepared_xacts`
sichtbar; es wird keine fremde Sitzung mehr gezählt. Ihre Rücknahme löscht
den Eintrag und lässt die künstliche Tabelle unverändert. Normale
Testcluster behalten die deaktivierte Einstellung. Ein weiterer Test
zeigt, dass eine reversible PostgreSQL-Anmeldesperre neue Verbindungen
abweist, aber eine schon offene Testverbindung selbst danach eine neue
Schreibtransaktion beginnen kann. Nach kontrolliertem Trennen blieb kein
Testdatensatz zurück; nach Aufheben der Sperre funktionierte die Anmeldung
wieder. Weder das Sperren neuer Anmeldungen noch ein leerer Schnappschuss
belegt für sich einen dauerhaften Schreibstopp auf beiden Hosts.

Die Operationsprüfung umfasst zusätzlich 37 simulierte Offsite-Fälle:
Verlust des überwachenden Prozesses, Sperrdateiwechsel, unklare oder
abweichende Empfangsbestätigung und unterbrochene Bereitstellung des
Clients. Die Testdateien liegen bewusst auf tmpfs. Das prüft Logik und
Prozessverhalten, belegt aber weder Festplattenhaltbarkeit noch eine
Wiederherstellung von einem zweiten Host.

## Ergänzung am 08.12.2026: Bereinigung der Restore-Laufzeiten

In künstlichen Verzeichnissen testete die echte Bereinigungsfunktion ihre
beiden Prüfzeitpunkte mit echten Dateisperren. Eine erst zwischen
Vorprüfung und gesperrter Prüfung sichtbar gewordene Prozessreferenz
hielt die betroffene Laufzeit zurück. Ein zwischenzeitlich fehlender
Wiederherstellungsnachweis bewahrte alle Verzeichnisse und gab die
geordnete Sperre wieder frei. Nach einer simulierten Dateisystemstörung
während des zweiten Löschschritts blieb der Sperrbeleg erhalten; die
nächste Bereinigung durfte nicht starten. Aktuelle und vorherige
Laufzeit blieben stets erhalten. Die Prüfungen verwenden künstliche
Prozessreferenzen, Testnachweise und Laufzeitverzeichnisse; sie
erklären weder einen früheren Fehler des Systemdienstes noch belegen
sie die historische Vollständigkeit des Löschjournals. Die lokale
Gruppe aus Laufzeitbereinigung, Backup-Aufbewahrung, Release-Schutz
und Monitor bestand mit 82 Tests und 39 Untertests.

## Wiederherstellung bleibt offen

- Der bereits dokumentierte Wiederherstellungscheck nach Version
  `1.38.176+331` prüfte eine getrennte Wiederherstellung und einen
  Offsite-Abgleich. Er war **kein** unabhängiger Restore aus der Offsite-Kopie
  und belegte **nicht** das vollständige Löschjournal. Das sind historische
  Ergebnisse des [Produktionsstands vom 29.11.](STATUS.md), nicht aktuelle
  Beobachtungen.
- Die heutige lokale Suite für Journalabgleich, isoliertes Restore-Ziel,
  Überwachung, Cutover-Vorprüfung und Aufbewahrung bestand mit **98 Tests
  und 34 Untertests; ein Test wurde übersprungen**. Besonders wichtig:
  Fehlt derselbe Löschbeleg sowohl im Journal als auch in der Outbox, können
  sich beide Bestände widerspruchsfrei vergleichen lassen, obwohl das alte
  Objekt im isolierten Restore erhalten bleibt. Der Monitor muss eine
  unbelegte Vollständigkeitsbehauptung weiter ablehnen.
  [Versuchsaufbau und Grenzen](ERASURE_PROOF_BOUNDARIES_2026_11_28.md).
- Für die Abnahme fehlen ein unabhängig bestätigter Ausgangspunkt, die
  nachgewiesene Abdeckung aller Lösch- und Retentionwriter, der koordinierte
  Schreibstopp auf beiden Hosts und die nachvollziehbare Prüfung noch
  zulässiger älterer Sicherungen. Ein neu etablierter Nachweis kann nicht
  rückwirkend für unbekannte historische Löschungen bürgen. Ein
  eigenständiger Offsite-Restore braucht eine ausdrücklich isolierte und
  freigegebene Zielumgebung, einen authentifizierten aktuellen Abgleich,
  getrennte Geheimnisse und nachgewiesenen Widerruf alter Sitzungen und
  Tokens. Die 14-Tage-Grenze ist am tatsächlich verwendeten Bestand zu
  prüfen, nicht aus den lokalen Tests abzuleiten.

## Deployment und migrationsbewusster Rückweg bleiben offen

- Der historische [Produktionsstand](STATUS.md) verbindet den signierten
  öffentlich heruntergeladenen Direct-Build mit Version `1.38.176+331`
  und Quellstand `a4bd7474`. Der dokumentierte Play-Build ist keine
  Store-Veröffentlichung. Das Versionsprotokoll ist kein aktueller
  HTTPS-, Download- oder Rollback-Nachweis.
- Ein Fehler nach einem versuchten Schreibdienststopp führt im
  [aktuellen Aktivierer](../deploy/activate.py) zum bestmöglichen Stopp
  und zur ausdrücklichen Betreiberprüfung. Der Fehlerpfad startet weder die
  alten Writer neu noch zeigt er automatisch auf den alten Stand. Ein
  unverändertes Schema allein beweist weder, dass alle Writer beendet sind,
  noch dass Daten und relevante Dienste für einen Rückweg konsistent sind.
- Der Schutzmarker deckt den geprüften historischen Prune nur ab, wenn der
  Löschplan nicht schon vor Markeranlage entstanden ist. Er schützt nicht
  vor beliebigen älteren, nicht kooperierenden Werkzeugen. Ein aktiver
  Alt-Prune muss geordnet beendet und bis zum Ende ausgeschlossen sein.
  [Isolierte Gegenversuche](ROLLBACK_SNAPSHOT_FEASIBILITY_2026_11_05.md).
- Zur vollständigen Abnahme muss ein freigegebener nichtproduktiver Lauf
  mit repräsentativem systemd/Caddy/PostgreSQL die tatsächliche
  Dienstumschaltung, Migration und Rückkehr am gleichen Testhost nachweisen.
  Vor Rückkehr gehören der Abgleich der Writer und aktiven Aufträge, der
  Release-Zeiger, des Schemas und seit Aktivierung neuer Daten dazu. Für
  nicht kompatible Stände ist der getrennte Restore-Weg erforderlich, kein
  spontanes Downgrade. Nach Aktivierung und Rückkehr sind HTTPS-Health samt
  Quellstand, Web-Direktlinks, anonyme Schutzgrenzen sowie Größe, Hash und
  eingebettete Version der signierten Direct-APK zu vergleichen.

## Lokale Prüfergebnisse zum Deployment

- **Echte HTTPS-Proxyprobe mit zwei künstlichen Releases:** Der optionale
  Test `scripts/tests/test_caddy_release_loopback.py` lief mit Ubuntu-Caddy
  2.6.2 direkt aus dem entpackten Paket, ohne Installation. Ein ausdrücklich
  gesetztes `SCHULPILOT_TEST_CADDY_BIN` wählt das Testprogramm. Die angepasste
  Projektkonfiguration lauscht ausschließlich auf 127.0.0.1, hat keine
  Verwaltungsschnittstelle und verwendet nur ein Testzertifikat. Beim
  atomaren Wechsel alt → neu → alt wurden SPA-Direkteinstieg und CSP,
  API-Weiterleitung inklusive 404-Grenze, Weiterleitung des alten Hosts
  und Download-Bytes geprüft. Die Backend-Antwort stammt von einer
  künstlichen API. Mit `SCHULPILOT_TEST_CADDY_SYSTEMD=1` bestand dieselbe
  Probe auch als neue temporäre systemd-Benutzereinheit; das Ende wurde
  mit inaktiver und vollständig entfernter Testeinheit geprüft.
  Weder produktive TLS-Ausstellung und Signierung noch die Umschaltung
  der echten Systemdienste, Datenbankmigration und Wiederanlauf sind
  damit belegt.
- **Migration und Rückweg der Weboberfläche zusammen geprüft:** Mit
  `SCHULPILOT_TEST_CADDY_DB=1` über `scripts/test_postgres.py` lief die
  systemd-/HTTPS-Probe zusätzlich auf einem frisch erstellten, nur per
  lokalem Unix-Socket erreichbaren PostgreSQL-16-Testcluster. Alembic
  führte die echte Projektmigration von `0071` auf `0072` aus. Die
  künstliche API bestätigte über HTTPS den neuen Index und beide
  vor beziehungsweise nach der Migration gespeicherten Testzeilen.
  Nach Rückstellen des Web-Zeigers blieb das Schema wie beabsichtigt bei
  `0072`; beide Testzeilen blieben sichtbar. Das beweist keinen Start
  einer älteren echten API oder einen produktiven Datenbankrückweg.
  Weder der Aktivierer noch produktive Dienste wurden dazu aufgerufen.

- `SCHULPILOT_TEST_REAL_SSH=1 python -m pytest -q scripts/tests/test_deploy_real_ssh.py`:
  **2 bestanden**. Eine echte Loopback-SSH-Verbindung wurde bei künstlichem
  Upload und pausierter Aktivierung getrennt. Staging und Lease überlebten
  den Abbruch; konkurrierendes Staging, Prune und Rückweg wurden entsprechend
  den jeweiligen Szenarien blockiert. Die Aktivierung lief in einem
  absichtlich abgekoppelten Testprozess mit simulierten Diensten.
- `python -m pytest -q scripts/tests/test_activation_failure_quiescence.py
  scripts/tests/test_first_install_guard.py scripts/tests/test_release_timestamp.py`:
  **63 bestanden, 1 übersprungen**. Der PostgreSQL-spezifische
  Erstinstallationsfall benötigt einen separaten Testcluster. Diese Gruppe
  behandelt den lokalen Fehlerpfad, Installationsschutz und servergebundene
  Release-Zeitstempel unter künstlichen Bedingungen.
- **Isolierte Wiederholung des ausgelassenen Erstinstallationsfalls:** Der
  PostgreSQL-16-Test bestand über einen lokalen Unix-Socket auf tmpfs
  (Quellstand `3dfa591f`). Die leere künstliche Testdatenbank wurde
  akzeptiert, eine absichtlich befüllte abgelehnt. systemd wurde nur zu
  neu erzeugten Testnamen abgefragt. GitHub CI führt diesen Fall zusätzlich
  mit eigenem Prüfbericht aus; ein fehlender oder übersprungener Fall darf
  nicht als bestanden zählen. Diese Probe ist kein echter Installations-,
  Aktivierungs- oder Rückrolltest.
- **Isolierte Prüfung der verschlüsselten Eingabedatei:** Die
  Wiederherstellungsprobe prüft eine private reguläre Datei per offenem
  Dateideskriptor. Ein unerwartetes Dateiende bricht ab, statt die
  Leseoperation zu wiederholen. Links, nicht private Dateien und ein
  Wechsel der Archivdatei während des Lesens werden abgelehnt. Nach
  Authentifizierungsfehlern bleibt kein teilweise entschlüsseltes Archiv
  zurück. 24 künstliche Fälle und 34 Untertests zu Archivprüfung und
  Monitor bestanden; keine reale Sicherung wurde gelesen.
- **Archivinhalt und echte isolierte Wiederherstellung:** Die Probe
  verlangt vor dem Anlegen ihrer Datenbank genau einen PostgreSQL-Dump im
  Custom-Format und einen Upload-Ordner. Ein leerer Upload-Ordner ist
  zulässig. Tests durchlaufen den aktuellen Sicherungsschreiber,
  authentifiziertes Entschlüsseln und Entpacken mit künstlichen Daten;
  fehlende Pflichtbestandteile und ein unbekanntes Dump-Format werden
  abgelehnt. Die vier fokussierten Testsammlungen bestanden mit 59 Tests
  und 34 Untertests. Separat erzeugte ein echter PostgreSQL-16-Cluster
  einen Custom-Dump der künstlichen Testdatenbank über einen privaten
  Unix-Socket ohne TCP. Nach dieser Vorprüfung stellte `pg_restore`
  den Testdatensatz in einer zweiten Datenbank desselben isolierten
  Clusters wieder her. Auch die künstliche Upload-Datei war vorhanden.
  Das belegt den getesteten Nutzdatenweg, nicht die Vollständigkeit
  historischer Archive oder einen Wiederanlauf über zwei Hosts.
- **Zuordnung wiederhergestellter Bilder:** Nach dem Abgleich mit dem
  Löschjournal prüft die isolierte Probe, ob zu jedem noch vorhandenen
  Heftfoto- oder Profilbild-Verweis eine nichtleere reguläre Datei gehört.
  Fehlende Dateien oder ein Widerspruch zwischen erhaltenen Verweisen
  und Löschpfaden verhindern einen neuen Erfolgsbericht. Künstliche
  Tests prüfen vollständige und unvollständige Kopien, leere Dateien
  und die Entfernung nicht mehr benötigter Bilder. Geprüft wird die
  Präsenz, nicht der Inhalt oder eine versionsgenaue Prüfsumme der Bilder.
  Der Gesamtpunkt und die Prüfung historischer Sicherungen bleiben offen.
- **Erfolgsbericht bei Schreibabbrüchen:** Ein neuer Bericht wird privat
  im selben Verzeichnis geschrieben, synchronisiert und atomar eingesetzt.
  Der Marker für die Erstprüfung wird erst nach Synchronisierung dieses
  Verzeichniseintrags entfernt. Künstlich ausgelöste Fehler beim
  Synchronisieren der Datei oder des Verzeichnisses führen nicht zu einer
  Erfolgsmeldung. Die Prüfung umfasst die Reihenfolge der Schreibvorgänge,
  nicht das Verhalten bei einem echten Stromausfall.
- **Zuordnung zur geprüften lokalen Sicherungsdatei:** Neue Berichte
  erfassen nach erfolgreicher Authentifizierung die lokale Dateikennung,
  Größe, Zeitmerkmale und die SHA-256-Prüfsumme der verschlüsselten Datei.
  Die Aufbewahrungsprüfung vergleicht die Dateimerkmale unter der vorhandenen
  Sperre. Wenn alte Dateien als Löschkandidaten vorliegen, vergleicht sie
  zusätzlich die verschlüsselten Bytes, weil Dateizeitmerkmale bei sehr nahen
  Schreibvorgängen gleich bleiben können. Ohne Kandidaten findet kein
  zusätzlicher vollständiger Lesevorgang statt. Ältere Berichte ohne
  Zuordnung behalten die bisherige Prüfung, bis ein neuer Bericht vorliegt.
  Das ist keine Entschlüsselung durch den Aufbewahrungsdienst und kein
  Nachweis für eine Offsite-Kopie oder vollständige Löschhistorie.
- **Bericht bis zur Aufbewahrungsentscheidung:** Der Monitor liest Berichte
  und Erstprüfmarker größenbegrenzt als reguläre Dateien. Verweise, mehrfach
  verlinkte Dateien und Pipes gelten nicht als gültige Meldung. Ungültige
  Berichte erhalten auch mit vorhandenem Erstprüfmarker keine Schonfrist.
  Ein synthetischer gemeinsamer Test prüft Authentifizierung, Schreiben,
  Monitor und Aufbewahrung im Trockenlauf: Eine ausgetauschte Datei wird
  selbst bei gleichen verschlüsselten Bytes nicht als das geprüfte Archiv
  akzeptiert. Die Löschhistorie bleibt ausdrücklich ungeprüft.
- **Abnahme des Sicherungsbelegs unmittelbar vor dem Versionswechsel:**
  Archiv und Begleitstatus bleiben bis zum abschließenden Dateiabgleich
  gemeinsam geöffnet. Die Prüfung liest höchstens 8193 Statusbytes und
  akzeptiert höchstens 8192; sie prüft nach dem Lesen auch das
  ursprünglich geöffnete Verzeichnis. Die künstlichen Tests prüfen
  unveränderte Belege und zwischenzeitlich ausgetauschte oder gewachsene
  Dateien. Die Prüfung authentifiziert das Archiv nicht und schützt
  nicht gegen Änderungen nach ihrem Ende.
- **Älteres Schema als echte PostgreSQL-Sicherung:** Eine mit Alembic
  tatsächlich auf Stand `0046` angelegte Testdatenbank mit künstlichen
  Familien- und Push-Datensätzen wurde per `pg_dump` gesichert und separat
  wiederhergestellt. Die aktuelle Wiederherstellungsroutine migrierte
  auf den aktuellen Kopfstand, widerrief alte Sitzungen und entfernte
  Push-Freigaben und -Warteschlangen. Die alte Testdatenbank blieb
  unverändert. Die PostgreSQL-CI verlangt diesen konkreten Testnachweis.
  Dieselbe künstliche Sicherung enthielt außerdem Heftfoto, Profilbild
  und eine unreferenzierte Datei. Die nach der Datenbankmigration übrig
  gebliebenen Verweise zeigten genau auf die beiden erhaltenen Dateien;
  beide Test-Prüfsummen stimmten, die unreferenzierte Datei wurde entfernt.
  Das ist kein Nachweis für reale historische Archive oder vollständige
  Löschhistorie.
- `python -m pytest -q scripts/tests/test_deploy_coordination.py
  scripts/tests/test_stage_release.py scripts/tests/test_deploy_repair_state.py
  scripts/tests/test_rollback_snapshot_feasibility.py
  scripts/tests/test_restore_release_guard.py
  scripts/tests/test_offsite_supervised_handoff.py
  scripts/tests/test_release_attestation.py`: **138 bestanden,
  13 Untertests bestanden, 1 fehlgeschlagen**. Fehler:
  `test_internal_entry_runs_actual_pull_on_synthetic_transport` erhielt
  `READY`, aber nicht `DONE` innerhalb der fünf Sekunden.
  Die Einzelwiederholung auf normalem `/tmp` erreichte denselben
  Zeitablauf. Mit unverändertem Test in einem frischen temporären
  Verzeichnis unter `/dev/shm` bestand der Fall in **0,61 Sekunden**.
  Der Vergleich zeigt eine Abhängigkeit von der Testumgebung, erklärt aber
  nicht abschließend die Ursache und belegt keine Persistenz auf echter
  Platte. Keine Frist oder Produktlogik wurde geändert.

Beim erneuten isolierten Lauf auf dem lokalen ext-Dateisystem bestand der
zuvor zeitüberschrittene Offsite-Handoff-Test in 3,37 Sekunden. Die künstlichen
Archiv- und Journalbytes sowie der Erfolgsmarker waren vorhanden. Damit ist
der frühere Timeout nicht erklärt; weder Zeitgrenzen noch Produktlogik
wurden für diesen Wiederholungsversuch geändert.


### Ältere API nach Vorwärtsmigration

Die lokale Probe startet die tatsächliche FastAPI-Laufzeit mit
Produktionsmodus in drei getrennten Prozessen (alter Quellstand
`b63098f2`, neuer Arbeitsstand, wieder `b63098f2`). Es werden nur
ein neues temporäres Datenverzeichnis, eine künstliche Familie und die
geschützte Socket-Datenbank des PostgreSQL-Runners verwendet. Über den
echten Login und den privaten Runden-Endpunkt lässt sich die vor der
Migration angelegte Runde nach der Änderung wieder öffnen. Ohne Anmeldung
bleibt sie in jeder Phase gesperrt. Die alte Software liest nach der
Rückkehr den neuen Testwert mit unverändertem Schema 0072, neuem Index und
beiden Prüfzeilen. Es gibt keinen echten Anbieteraufruf oder Zugriff auf
bestehende Familien.

Die Probe ist ein eigener Start mit leerem Testcluster und mit
verfügbarem Git-Objekt des alten Stands:

```bash
TMPDIR=/dev/shm SCHULPILOT_TEST_CADDY_DB=1 SCHULPILOT_TEST_OLDER_API=1 \
  python scripts/test_postgres.py \
  scripts/tests/test_caddy_release_loopback.py::test_real_older_api_reopens_after_forward_migration
```

Der frühere Caddy-/systemd-Test hat bewusst einen anderen Einstiegspunkt
und benötigt seinen eigenen frischen Testcluster. Diese API-Probe ersetzt
weder die echte Aktivierung durch den Release-Installer noch einen
vollständigen Rollback mit Worker, Caddy, signiertem APK und zweitem Host.

Der Worker-Nachweis ist ein eigener Test, nicht ein optionaler Teil der
API-Probe. Der isolierte Runner übernimmt dafür nur das ausdrücklich
angegebene Schaltsignal. Jede Phase muss genau einen weiteren gespeicherten
Auftrag nachweisen; eine gesunde API ohne Worker reicht nicht. Die
anonyme Gegenprobe enthält weder Anmeldecookie noch Zugriffstoken.

```bash
TMPDIR=/dev/shm SCHULPILOT_TEST_CADDY_DB=1 SCHULPILOT_TEST_MIGRATED_WORKER=1 \
  python scripts/test_postgres.py \
  scripts/tests/test_caddy_release_loopback.py::test_real_older_worker_processes_jobs_after_forward_migration
```

Auch dieser Nachweis ersetzt nicht die gemeinsame Abnahme über echten
Release-Installer, systemd und Caddy in einem getrennten System.

### Gemeinsamer lokaler HTTPS-Zugriffsweg

Diese Probe startet hinter einem durchlaufenden, auf Loopback begrenzten
Caddy nacheinander echte alte, neue und erneut alte Uvicorn-Prozesse.
Die Web-Testseite folgt der Release-Umschaltung. In jeder Phase verarbeitet
der zugehörige echte Worker genau einen künstlichen Auftrag. Über das
lokale TLS kann das Testkind alle bis dahin gespeicherten Runden öffnen;
ohne Anmeldung antwortet dieselbe Route mit HTTP 401. Die migrierte
PostgreSQL-Datenbank bleibt nach Rückkehr auf dem neuen Schema. Es gibt
weder eine Verbindung zu echten Familien noch einen externen Anbieteraufruf.

Der genaue Testname und eine neue leere Socket-Datenbank sind erforderlich:

```bash
TMPDIR=/dev/shm SCHULPILOT_TEST_CADDY_DB=1 SCHULPILOT_TEST_CADDY_REAL_API=1 \
  SCHULPILOT_TEST_CADDY_BIN=/pfad/zum/lokal-geprüften/caddy \
  python scripts/test_postgres.py \
  scripts/tests/test_caddy_release_loopback.py::test_real_caddy_reaches_actual_api_and_worker_rounds_through_release_reversal
```

Mit `SCHULPILOT_TEST_CADDY_SYSTEMD=1` laufen Caddy, API und Worker
als temporäre systemd-Benutzereinheiten. In jeder der drei Phasen wird
je eine neue API- und Worker-Einheit gestartet. Der Test prüft die
Arbeitsordner der Hauptprozesse, das Entfernen aller sieben Einheiten
und die Freigabe des ausschließlich lokal gebundenen API-Ports nach
jedem Stopp. Der API-Testprozess darf keine TCP-Verbindungen nach außen
aufbauen. Dafür einen kurzen, privaten `--basetemp`-Pfad angeben.
Der produktive Release-Installer, die eigentlichen Systemdienste und
der Rückweg auf einem zweiten Host sind damit nicht abgenommen.

#### Arbeitsverzeichnis der lokalen Testdienste am 21.12.2026

Bei einer Probe meldete systemd die temporäre Benutzereinheit bereits
als aktiv, während ihr Hauptprozess noch in `/` stand. In einem
gesonderten Versuch kam eine HTTPS-Antwort zu spät. Beide Prüfungen
bestanden bei einem weiteren Lauf mit unveränderten Fristen.

Die [lokale Probe](../scripts/tests/test_caddy_release_loopback.py)
fordert für Caddy, API und Worker jetzt `Type=exec` an. Beim Start prüft
sie den gemeldeten Typ und das tatsächliche Arbeitsverzeichnis. Die alte
Variante meldete `simple` und scheiterte an dieser Prüfung. Die
HTTPS-Anfrage behält ihre Zeitgrenze von einer Sekunde. Die installierten
Systemdienste bleiben unverändert.

Mit je einem frischen PostgreSQL-16-Cluster bestanden getrennt die alte API,
der Worker, der lokale Caddy-Wechsel und der gemeinsame HTTPS-Versuch
über die Migration von `0071` auf `0072`. Die gemeinsame Probe beendete
alle sieben temporären Dienste. Ein Sammelaufruf auf derselben Datenbank
wird nach der ersten Migration vom Schutz vor vorhandenen Tabellen
abgewiesen. Für jede Probe deshalb den einzelnen Testnamen an
`scripts/test_postgres.py` übergeben.

### Stopp der bisherigen Schreibdienste prüfen

Vor der letzten Sicherung, vor dem Austausch des Release-Zeigers und vor
Migration oder kompatiblem Rückweg verlangt der Aktivierer einen aktuellen
systemd-Schnappschuss. Beide bekannten Dienste müssen geladen, inaktiv und
ohne Hauptprozess, Kontrollprozess, aktive Kontrollgruppe oder ausstehenden
Job sein. Ein Fehler oder mehrdeutige Ausgabe bricht ab. Die Prüfung deckt
keine externen Neustarts nach dem Schnappschuss und keine fremden
Datenbankverbindungen ab. Getestet wurden künstliche Statusmeldungen und
Fehler, nicht der Stopp der Installation.

### Release-Zeiger ohne Lücke aktualisieren

Die Aktivierung legt neue Verweise zunächst separat im geöffneten
Release-Wurzelverzeichnis an. Sie ersetzt jeden Zeiger atomar und meldet
erst nach erfolgreichem Verzeichnisabgleich die Aktivierung als abgeschlossen.
Fehler vor dem Ersetzen lassen den bisherigen Rückkehr-Zeiger unverändert.
Ist das Ersetzen des aktuellen Zeigers gelungen, aber die Synchronisierung
fehlgeschlagen, bleibt der sichtbare Zustand zur manuellen Prüfung erhalten.
Migration und Start neuer Schreibdienste bleiben aus. Eine unerwartete
normale Datei statt eines Rückkehr-Zeigers führt vor Dienständerungen zum
Abbruch. Die künstlichen Fehlerfälle wurden auch auf dem lokalen Dateisystem
geprüft; Stromausfall, physische Datenträgerfehler oder produktive Aktivierung
sind damit nicht nachgewiesen.

Das bisherige Release muss direkt im verwalteten Veröffentlichungsbaum
liegen. Ein relativer Zeiger auf ein solches Verzeichnis ist möglich;
verschachtelte Ziele, zusätzliche Verweise oder beschreibbare fremde
Verzeichnisse sind es nicht. Die Identität des Verzeichnisses wird beim
Wechsel und vor der Veröffentlichung als Rückkehrziel nochmals geprüft.
Lokale Tests simulieren einen Austausch nach der zweiten Sicherung und
nach dem Caddy-Reload. Sie ersetzen keine Abnahme bei gleichzeitigen
privilegierten Eingriffen am Produktivsystem.

### Systemprobe im getrennten Ubuntu-Gast

Am 7. Dezember bestand eine vollständige dreiphasige Systemprobe mit
dem Release-Aktivator, systemd, Caddy, API, Worker und PostgreSQL 16.
Der Ubuntu-Gast hatte kein Netzwerk und keine Freigabe auf Host-Dateien.
Nur die Gastkopie des Aktivators verwendete eine längere Startfrist.

| Phase | Aktiver Backendstand | Verifiziertes Schema |
| --- | --- | --- |
| Ausgang | `b63098f223f24965db32115a0a43ce33e71bbaa7` | `0071` |
| Migration | `bc91d7eb1ede5f1b4274c9bcbb443f1beae31192` | `0072` |
| Kompatible Rückkehr | `b63098f223f24965db32115a0a43ce33e71bbaa7` | `0072` |

Nach der Rückkehr blieb der neue, nicht eindeutige Index auf
`job_id` erhalten. Der Aktivator startete wieder die alte API und den
alten Worker aus dem erwarteten Release-Verzeichnis. Der vom Release
getrennte Restore-Reader blieb auf dem neuen Stand. HTTPS lieferte in
jeder Phase die passende Release-Kennung, einen authentifizierten Zugriff
auf alle bisherigen künstlichen Runden und HTTP 401 ohne Anmeldung.
Je Phase wurde genau ein künstlicher Lernauftrag ohne externe Anbieter
oder Kosten verarbeitet. Der äußere Runner endete mit Status 0 und
bestätigte alle drei Phasen nach Prüfsummenabgleich der Eingaben.

Frühere Anläufe lieferten nur den alten Stand: einmal reichte der
Gastspeicher nicht aus, einmal lief das äußere Zeitbudget ab. Der erfolgreiche
Lauf nutzte eine getrennte Testplatte mit 12 GiB. Temporäre Timer für
Monitor und Aufbewahrung lösten Fehlstarts aus; sie gelten hier nicht als
geprüft. Statische Testmarker ersetzen keinen signierten APK-Build und
keine Abnahme des öffentlichen Webartefakts. Die Standard-Startfrist,
das aktuelle Produktionspaar in dieser historischen Probe, der Betrieb mit öffentlichen Zertifikaten
und historische Journalvollständigkeit sind nicht nachgewiesen. Der
Live-Dienst wurde bei dieser Probe nicht verändert.


### Rückwegprobe mit dem aktuellen Release-Paar

Im getrennten Ubuntu-Gast wurden am 8. Dezember die echten Backend- und
Dienststände der aktuellen und unmittelbar vorherigen Live-Version getestet:
`a4bd7474ae192ba0c7f7e12a34ea33a5d43cac7f` (1.38.176) →
`238176ce7fa6f39ae45e5be925be82fbd8ef9c8b` (1.38.177) → 1.38.176.
Alle drei Phasen wurden auf Schema `0072` bestätigt. Die Rückkehr
erhielt die mit beiden Versionen gespeicherten künstlichen Lernrunden sowie
den unabhängigen Restore-Reader auf dem neueren Stand. API und Worker
liefen aus dem jeweils erwarteten Release-Verzeichnis, der geschützte
Zugriff funktionierte über lokales HTTPS. Alle Eingaben bestanden den
Prüfsummenabgleich; der Runner endete mit Status 0.

Diese Probe belegt Versionskompatibilität bei gleichbleibendem Schema,
keine zusätzliche Migration. Sie nutzte eine verlängerte Startfrist im
Gast und statische Marker anstelle der öffentlichen Web- und APK-Artefakte.
Sie verändert und ersetzt weder den Produktions- noch einen zweiten
unabhängigen Datenwiederherstellungstest. Live bleibt 1.38.177.

### Nachweisstand am 08.12.2026: Was vor der Freigabe noch fehlt

Auf `8cf98a5a3ccae293d75cb854703673c73e172968` bestanden **73 isolierte
Tests und 13 Untertests ohne Überspringer**. Die Prüfung deckte die
Artefaktbindung, Release-Zeitstempel, Erhalt des Reparaturdienstzustands,
Offsite-Voraussetzungen, getrennte Restore-Laufzeit und öffentliche
Überwachung mit künstlichen Eingaben ab. Sie änderte weder Dienste noch
Daten in Produktion. Reproduzierbar mit:

```bash
python -m pytest -q \
  scripts/tests/test_release_attestation.py \
  scripts/tests/test_release_timestamp.py \
  scripts/tests/test_deploy_repair_state.py \
  scripts/tests/test_offsite_deploy_feasibility.py \
  scripts/tests/test_restore_release_guard.py \
  scripts/tests/test_watch_public.py
```

| Teilnachweis | Belegt | Grenze und nächster Schritt |
| --- | --- | --- |
| Kompatible Rückkehr | Die obige Probe mit dem Live-Paar startete beide Backends im Gast; synthetische Lernstände blieben erhalten. | Vor einem weiteren Live-Wechsel den konkreten Kandidaten mit seinen vorgesehenen Artefakten prüfen. Die Gastprobe ersetzt keinen produktiven Rückweg. |
| Sicherung nach der Freischaltung | [Produktionsprotokoll](STATUS.md): isolierte Wiederherstellung auf dem Server und übereinstimmende Prüfsummen der verschlüsselten Kopie auf beiden Rechnern. | Die Kopie wurde auf dem zweiten Rechner nicht wiederhergestellt. Dafür ist ein ausdrücklich isoliertes Ziel erforderlich. |
| Historische Löschungen | Die Schutzprüfung benennt die Beweisgrenze. Aktuelle, authentifizierte Einträge sind kein Beleg für fehlende historische Einträge. | Nur eine unabhängige Quelle kann alte Lücken schließen. Ein neuer Ausgangspunkt und ein koordinierter Schreibstopp können nur die anschließend abgedeckte Zeit belegen. |

Beide P0-Hauptpunkte bleiben offen. Ein unvollständig belegter historischer
Stand wird durch diese Prüfung nicht zur produktiven Wiederherstellung
freigegeben. Die bestehende Live-Version blieb unverändert.

### Künstliche verschlüsselte Kopie auf dem zweiten Rechner

Am 08.12.2026 lief auf dem unabhängigen Entwicklungsrechner die bestehende
PostgreSQL-Restoreprobe mit einem echten künstlichen Dump aus Schema 0046
und diesmal mit dem normalen verschlüsselten Archivformat. Der Test ersetzte
ausschließlich den Aufruf des produktiven Dump-Kommandos durch einen echten
Dump der lokalen, nur per Unix-Socket erreichbaren Testdatenbank. Die
Verschlüsselung und Publikation liefen durch den Projektcode. Eine
eigenständige Kopie im privaten Testverzeichnis hatte dieselbe SHA-256-Summe;
der Restore-Reader bestätigte die authentifizierte Summe vor dem Entpacken.

Aus der Kopie wurden Datenbank und Bilder geprüft. Der getrennte Zielstand
wurde migriert; gespeicherte Bildprüfsummen stimmten, alte Sitzungen und
Geräteregistrierungen wurden entwertet. Der ursprüngliche Testdatenstand
blieb unverändert. Kein bestehendes Offsite-Archiv, kein produktiver
Wiederherstellungsschlüssel und keine produktive Datenbank wurden verwendet.
Das belegt die technische Probe auf diesem Rechner, nicht das Wiederherstellen
einer dort vorhandenen Produktionskopie und auch nicht die historische
Vollständigkeit des Löschjournals.

## Löschungen und Wiederherstellung in zwei Gästen am 21.12.2026

Codex prüfte die Versionen `1.38.196+351` (`6bf28301`) und
`1.38.197+352` (`93307f9b`) mit signierten Direct-APKs, den jeweiligen
Webdateien und echten Diensten in isolierten Ubuntu-24.04-Gästen.
Alle Daten waren künstlich. Die Gäste liefen auf demselben KVM-Host,
hatten getrennte System- und Datenlaufwerke und nur Loopback.
Die Skripte zur Steuerung der Gäste lagen außerhalb des Repositories.

### Vier Sicherungen mit nachträglicher Löschung

Der Quellgast begann mit einer künstlichen Runde und einem eigens leeren
Journal. In jeder Phase kam eine weitere Runde über den Worker hinzu.
Die Testvorbereitung legte zwei unbestätigte Bildquellen im Testkonto
an. Die [Buchseite](../testdata/notebook_synthetic/buchseite.jpg) blieb
erhalten. Für jede Phase gab es einen neuen Datensatz für das
[künstliche Bruchblatt](../testdata/notebook_synthetic/brueche-gemischt.jpg).
Die Bildbytes stimmten mit dem [Testmanifest](../testdata/notebook_synthetic/manifest.json)
überein. Das Einrichten über die Datenbank prüft keinen Upload.

1. Beide Fotos über Caddy auf Loopback mit HTTPS anonym und anschließend
   als angemeldetes Kind abrufen. Anonym antwortete die API mit 401,
   angemeldet lieferte sie die erwarteten Bildbytes.
2. Den regulären [Sicherungsdienst](../deploy/backup.py) ausführen.
   Erst nach erfolgreichem Abschluss die unbestätigte Bruchseite über die
   [Löschfunktion](../backend/schulpilot/materials.py) des eigenen Kontos
   entfernen. Seite und Bild antworteten danach mit 404. Die Buchseite
   und alle Runden blieben lesbar.
3. Den [Wiederherstellungsdienst](../deploy/restore_check.py) starten,
   Archivname und Prüfsumme mit dem neuen Bericht abgleichen und die
   Bereinigung der getrennten PostgreSQL-Datenbank kontrollieren.

| Aktive Anwendung | Runden | Geprüfte Löschbelege | Entfernte Fotos | Erhaltene Fotos mit passender Prüfsumme |
| --- | ---: | ---: | ---: | ---: |
| +351 | 2 | 1 | 1 | 1 |
| +352 | 3 | 2 | 1 | 1 |
| Rückweg auf +351 | 4 | 3 | 1 | 1 |
| Erneut +352 | 5 | 4 | 1 | 1 |

In jeder Phase stimmte der Bestand nach dem Abgleich bis auf genau diese
eine Heftseite mit dem Stand vor dem Abgleich überein. Es gab keine
verwaisten Bilder. Der Dienst meldete Schema `0077`, eine authentifizierte
Wiederherstellung, gesperrte KI und widerrufene Sitzungen in der Kopie.
Die Wiederherstellungsdatenbank war nach dem Lauf entfernt. Auch der
Dienst zur Aufbewahrung der Sicherungen beendete alle vier Läufe erfolgreich.

### Welche Bereinigung gestoppt hat

Die [Bereinigung der Restore-Umgebungen](../deploy/prune_restore_runtimes.py)
ist ein eigener Dienst. Der kontrollierte Gegenversuch prüfte drei Stopps
anhand des Dienstjournals und der verbliebenen Verzeichnisse.

- Vor dem Umschalten der Anwendung verwendete die Wiederherstellung
  bereits den neuen Stand. Die Quellen stimmten noch nicht überein.
- Direkt nach der Aktivierung stimmten die Quellen überein, aber das
  Deployment hielt noch die Sperre. Ihr Inhalt blieb unverändert.
- Nach dem kompatiblen Rückwechsel arbeitete die App mit +351 und der
  Wiederherstellungsdienst weiter mit +352. Die Quellen wichen erneut ab.

Alle drei Aufrufe endeten mit Status 2. Beide Umgebungen blieben erhalten.
Ohne bestehende Sperre blieb keine neue zurück. Nach dem regulären Abschluss
der Aktivierung mit passenden Quellen gelang der Dienstlauf jeweils.
Der Monitor meldete nach dem Rückwechsel zusätzlich zur offenen
Journalvollständigkeit den fehlgeschlagenen Bereinigungsdienst.
Nach der erneuten Aktivierung von +352 blieb die Journalwarnung.
Für diesen Versuch gab es keine Löschkandidaten bei passenden Quellen.
Die sichere Bereinigung direkt nach einem Rückwechsel bleibt offen.

### Prüfung auf einer zweiten Maschine im Labor

Der Empfangsgast erhielt eine eigene leere Datenbank mit Schema `0077`.
Die Testschlüssel wurden über ein getrenntes, temporäres, schreibgeschütztes
Medium bereitgestellt. Die Verbindungen der Gäste beschränkten sich auf
einen privaten virtuellen seriellen Kanal. Beim [Offsite-Client](../scripts/offsite_backup.py)
ersetzte dieser Kanal den SSH-Transport. Inventar und Archivbytes kamen
aus dem [geschützten Archivzugriff](../deploy/backup_access.py). Für den
[Journalexport und die Bestätigung](../deploy/export_ledger.py) lief der
Projektcode. Die Bestätigung wurde direkt im Prozess aufgerufen.

Ein vor der vierten Löschung exportierter Beleg wurde danach als veraltet
abgewiesen. Der Erfolgsmarker blieb aus. Vor der Übertragung wurden im
Quellgast die Anwendungsschreiber und die beteiligten Timer angehalten.
Die [Dienstprüfung](../deploy/activation_health.py) und eine
PostgreSQL-Abfrage bestätigten in den geprüften Momenten inaktive
Schreiber, keine weiteren Clientverbindungen zur Anwendungsdatenbank,
keine vorbereiteten Transaktionen und keine unveröffentlichten Löschungen.

Im ersten vollständigen Paar bestätigte der Empfänger die Prüfsummen von
zehn verschlüsselten Archiven. Der aktuelle Journalstand wurde bestätigt.
Die jüngste Sicherung stammte noch aus der Zeit vor dem Schreibstopp.
Nach der Wiederherstellung auf dem Empfänger blieben fünf Runden und fünf
von sechs Heftseiten. Das inzwischen gelöschte Foto war entfernt. Die
Prüfsumme der erhaltenen Buchseite stimmte. Die Anwendungsdatenbank des
Empfängers blieb leer und der Quellbestand unverändert.

### Sicherung nach dem Schreibstopp

Im zweiten vollständigen Paar erfasste der HTTPS-Test die Zielkennungen
der vier erfolgreichen Löschungen getrennt vom Journal. Der Empfänger
verglich die Prüfsumme dieser sortierten Liste mit den vier verschiedenen
Zielen im entschlüsselten Journal. Dazu wurde derselbe Testkanal verwendet.

Erst nach dem Anhalten der Schreiber entstand eine weitere Sicherung.
Vor und nach der Sicherung blieben die Schreiber gestoppt und der
Journalinhalt unverändert. Der zweite Gast prüfte die Summen aller
11 übertragenen Archive. Mit demselben Journal stellte er die beiden
jüngsten Stände nacheinander in getrennten Testdatenbanken wieder her.

| Archiv | Seiten vorher | Seiten nachher | Entfernte Fotos | Runden nachher |
| --- | ---: | ---: | ---: | ---: |
| Vor der letzten Löschung | 6 | 5 | 1 | 5 |
| Nach dem Schreibstopp | 5 | 5 | 0 | 5 |

Beide Berichte bestätigten alle vier Löschbelege und die Prüfsumme des
verbliebenen Bildes. Die Prüfdatenbanken wurden entfernt. Der Empfänger
startete keine Anwendung. Auf der Quelle zählte der Test danach weiterhin
fünf Runden, fünf Heftseiten und vier Löschaufträge.

### Grenzen der Probe

Der Host lieferte seine synchronisierte Zeit über einen getrennten seriellen
Kanal. Chrony prüfte diese Zeit im Gast. Der reguläre Wiederherstellungsdienst
verlangte weiterhin die bestätigte Synchronisierung der Systemuhr.
Die Gäste hatten keine eigene externe Zeitquelle. Die Betriebssystemprüfung
für eine Netzverbindung lief mangels Netzkarte in eine Zeitüberschreitung.

In Vorversuchen verweigerte der Gast eine verschobene Zuordnung der
Testplatte. Weitere Starts endeten während der Paketvorbereitung oder vor
der Zeitbestätigung für die erste Phase. Alle Schutzprüfungen blieben aktiv.
Ausgewertet wurden nur vollständige Läufe.
Die Probe nutzte keine Produktionssicherung, keine physisch getrennten
Rechner und keinen produktiven SSH-Transport. Eine
lückenlose historische Löschabdeckung, eine dauerhafte Schreibsperre
und eine Freigabe zur produktiven Wiederherstellung sind weiterhin offen.
Alle Wiederherstellungsberichte beließen `activation_authorized` und
`erasure_journal_completeness_verified` auf `false`.
