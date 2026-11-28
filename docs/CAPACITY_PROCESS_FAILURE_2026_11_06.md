# Getrennte Prozessprüfung: Fotoimport unter Speicherdruck

**Status: offen, nicht produktionsreif abgenommen.** Auf Commit `060f5e0`
wurde mit ausschließlich künstlichen Bildern und Familien ein reproduzierbarer
Abbruch des API-Prozesses bei parallelen Fotoimporten beobachtet. Die API im
Test war wie der tatsächliche Dienst auf 350 MiB beschränkt; der Worker hatte
300 MiB. Es wurde keine Produktivlast erzeugt und keine Produktionsdatei oder
Konfiguration verändert. Es gibt damit keine Aussage über eine Anzahl
unterstützbarer Familien oder die Häufigkeit des Fehlers im echten Betrieb.

## Aufbau und Reproduktion

```sh
TMPDIR=/dev/shm nice -n 10 taskset -c 0 \
  /home/dennis/schulpilot/.venv/bin/python scripts/test_postgres.py \
  backend/tests/capacity_process_profile.py -s --tb=short
```

Der Test ist ausdrücklich kein regulärer CI-Test. Er benötigt Linux mit einer
nutzbaren `systemd --user`-Instanz und PostgreSQL 16. Er erstellt einen
privaten temporären PostgreSQL-Cluster und eine private Socketverbindung;
vor irgendeinem Inhaltstest verlangen Runner und Hilfsprozesse explizit die
isolierte Test-Datenbank und das Test-Environment. API und Worker werden in
getrennten kurzlebigen Benutzer-scopes mit der jeweiligen Speichergrenze und
`TasksMax=64` gestartet. Die CPU-Affinität beschränkt alle Prozesse auf einen
Kern; die Hostmaschine war nicht exklusiv reserviert. SQL-Datenbank und
Testdateien lagen hier im RAM-Dateisystem, das deshalb auch Speicherplatz
benötigt und nicht den Produktivdatenträger nachbildet. Der API-Port lauscht
nur auf `127.0.0.1`; die Hilfsprozesse verweigern Verbindungen zu anderen
Internetadressen. Der Worker verwendet ausschließlich eine fest eingebaute
künstliche Antwort nach zwei Sekunden, keine echten Anbieter oder Kindertexte.

Acht künstliche Familien senden je zwei idempotente Uploadanfragen, höchstens
acht gleichzeitig, für ein synthetisches JPEG mit 1.938.882 Byte. Während
Import und Wiederholungen liest ein anderer Client fortlaufend Übersichten.
Vor dem Import lieferten je 32 GET-Anfragen bei Parallelität 1, 4 und 8 jeweils
HTTP 200; gemessene p95: 49,43 / 196,33 / 422,13 ms. Während der Uploadphase
brach der API-Prozess durch `SIGKILL` ab, und Clients meldeten eine abgebrochene
HTTP-Verbindung. Der Wert `memory.peak` der API-cgroup betrug 367.001.600 Byte;
`memory.events` meldete `oom 1` und `oom_kill 1`. Dadurch erreichte der Test
den Workerabschnitt nicht. Eine spätere Wiederholung mit expliziter
`memory.max`-Prüfung meldete erneut `oom 1`, `oom_kill 1` und denselben
Grenzwert; die Übersichtsp95 waren 50,71 / 195,38 / 541,48 ms. Ein direkter
Aufruf des Hilfsprozesses ohne Testdatenbank sowie mit einem SQLite-Ziel wurde
jeweils vor dem Start abgewiesen. Kleine Stichprobe und RAM-Dateisystem schließen
Schlüsse über reale Lastgrenzen ausdrücklich aus.

Ein zusätzlicher mit `CAPACITY_LARGE=1` wählbarer Fall verwendet ein künstliches
3990×3990-JPEG (15.920.100 Pixel, 8.136.284 Byte), vier Familien und acht
Uploadversuche. Ein experimenteller Zwischenstand, der nur die Normalisierung
serialisierte und Vollbildkopien verringerte, stieß auch bei diesem Fall mit
parallel laufenden Übersichtslesern an das cgroup-Limit. Eine zusätzliche
Begrenzung vor dem Multipart-Einlesen bestand zwar einen Durchlauf ohne
Leseverkehr, erreichte aber bereits 363.618.304 Byte; mit laufenden Lesern
scheiterte sie erneut. Diese Zwischenstände wurden **nicht übernommen**.
Sie beweisen deshalb weder eine Behebung noch einen sicheren Durchsatz.

Bei der geprüft installierten Pillow-Version liefert
`draft('RGB', (3200, 3200))` für das 3990×3990-JPEG weiterhin 3990×3990 Pixel.
Eine stärkere JPEG-Dekodierung auf die nächste Stufe ergäbe 1995×1995 und
würde die bisherige maximale Darstellung von 3200 Pixeln unterschreiten. Eine
solche Qualitätsänderung oder eine Absenkung erlaubter Bildgrößen wurde nicht
vorgenommen. PNG, EXIF-Rotation und Bildbombenprüfung wurden durch diese
Untersuchung nicht geändert oder neu abgenommen.

## Lokal getesteter Lösungsstand

Ein isolierter Fotodecoder läuft als eigener lokaler Dienst in einer separaten
256-MiB-cgroup. API und Dienst überprüfen ihre Unix-Socket-Gegenstellen;
der Dienst erhält keine Provider- oder Datenbankkonfiguration. Fotoanfragen werden
vor dem Einlesen begrenzt, bei Überlast oder Dienstausfall mit 503 abgewiesen
und können ausdrücklich wiederholt werden. Nach dem Dekodieren werden
Sitzung, Familienberechtigung und Importfreigabe erneut geprüft. Das betrifft
Heft- und Klassenarbeitsfotos; andere Bildpfade wie Profilbilder und
Quellausschnitte sind nicht umfasst. Bildqualität, 16-MP-Grenze und erlaubte
Formate bleiben erhalten.

Ein lokaler PostgreSQL-Mischlastlauf mit vier künstlichen Familien, acht
15.920.100-Pixel-JPEG-Uploads, parallel lesenden Clients und einem einzelnen
CPU-Kern bestand. Fünf explizite Wiederholungen nach Überlast waren nötig;
acht Uploadantworten waren 201, die API-cgroup erreichte 226.934.784 von
367.001.600 Byte und die Fotodienst-cgroup 224.149.504 von 268.435.456 Byte;
kein OOM wurde gemeldet. Dies beschreibt genau diesen Lauf, keinen garantierten
Durchsatz oder allgemeine Überlastfestigkeit. Die lokale Socket- und
Systemd-User-Probe verwendete ausschließlich künstliche Daten. Eine separate
Systemd-Testunit zeigte beim Wechsel zwischen künstlichen Releases einen
korrekten Decoderwechsel und dass ein laufender Decoder beim Dienstneustart
beendet wurde; das ist keine Prüfung der Produktionsunit oder von activate.py.

Auf Basis `ee36ab8` bestand derselbe große JPEG-Mischlastfall erneut: vier
explizite Wiederholungen, acht erfolgreiche Uploads, API-Spitze 242.622.464
Byte und Fotodienst-Spitze 227.205.120 Byte, ohne OOM. Eine kurzlebige echte
System-Systemd-Testunit mit künstlicher DynamicUser-Identität und denselben
wesentlichen Sandboxdirektiven zeigte die erwarteten effektiven Werte. Ein
zugehöriger Negativtest verwehrte IPv4 und verbarg die geprüften D-Bus-,
Resolver-, PostgreSQL-, Provider- und privaten Datenpfade. Socketrechte,
berechtigte und falsche Peer-UID wurden ebenfalls geprüft. Sie verwendete
System-Python und eine künstliche Gruppe, nicht die produktiven Dienstkonten.

Ein weiterer Lauf mit einem stark komprimierbaren künstlichen RGBA-PNG derselben
Pixelzahl bestand mit vier expliziten Überlast-Wiederholungen; API-Spitze
140.439.552 Byte, Fotodienst-Spitze 174.780.416 Byte, kein OOM. Das ist kein
Nachweis für alle Bildinhalte oder weitere Lastkombinationen.

Authentifizierte Nutzer können den einzelnen Uploadslot wiederholt mit langsam
übertragenen Anfragen bis zur absoluten 60-Sekunden-Frist belegen; dies ist
eine bekannte Fairnessgrenze. Die zusätzlichen Mount- und Netznamespace-
Negativproben decken ausgewählte lokale Brokerpfade ab, keine vollständige
Prüfung gegen jede mögliche Kompromittierung. Ein produktiver Wechsel setzt
den unabhängigen Review, eine reale Testaktivierung mit Rückweg, gesicherte
Datensicherung und Prüfungen auf dem Zielsystem voraus. Insbesondere dürfen
Rollback und Pruning nicht mit alten Werkzeugen erfolgen, die den neuen Dienst
nicht kennen.

## Ergänzung: Stillstand beim Hochladen

Der lokale Stand begrenzt die Wartezeit auf das nächste Datenpaket zusätzlich
auf 15 Sekunden. Kommen Daten weiter an, beginnt die Inaktivitätsfrist erneut;
die absolute 60-Sekunden-Frist und die bisherigen Größen- und Bildgrenzen
bleiben bestehen. Die Tests prüfen fortlaufende Daten, Stillstand, die weiterhin
wirksame Gesamtfrist, die Freigabe des belegten Slots und einen tatsächlichen
langsamen lokalen HTTP-Socket. Ein bewusst tröpfelnder Transfer kann bis zur
Gesamtfrist weiter einen Slot belegen. Netzwerkqualität und produktive
Kapazität sind damit nicht umfassend abgenommen.

## Noch erforderlich

Die produktiven Dienstdefinitionen und die vollständige Aktivierungs- und
Rückrollkette müssen auf dem Zielsystem nachgewiesen werden. Die Mischlasten
und weitere parallele API-Wege müssen mit längerer Laufdauer und unter den
tatsächlichen Prozessgrenzen geprüft werden. Der große Roadmap-Punkt für
Kapazität bleibt offen.

## Erneute isolierte Messung und Reparatur des Test-Runners, 26.11.2026

Der erneute Lauf auf Basis `01ee17c` scheiterte zunächst bereits bei der
Sammlung: Der PostgreSQL-Runner setzt `TMPDIR` auf sein eigenes privates
Clusterdirectory, während beide Kapazitätshilfen dessen **Elternverzeichnis**
erwarteten. Dieser abgebrochene Lauf ist kein Lastnachweis. Die gemeinsame
Prüfung akzeptiert nun die beiden ausdrücklich geprüften Verzeichnisformen,
verlangt weiterhin private lokale Socket-/Clusterpfade und fragt vor der
Testfixture die tatsächliche Datenbank, Unix-Verbindung und das PostgreSQL-
Datenverzeichnis mit einem begrenzten, passwortlosen `psql`-Aufruf in einer
bereinigten Umgebung ab. Fehler oder Abweichungen brechen ab. Fünf künstliche
Schutzfälle decken falsche Datenbankidentität, unsichere Pfade und abweichende
Hilfsprozessumgebung ab. Dieselbe UID oder privilegierte lokale Prozesse sind
dadurch nicht gegen absichtliche Manipulation isoliert.

Der anschließende Test lief ausschließlich lokal mit isoliertem PostgreSQL,
einem CPU-Kern, vier künstlichen Familien, je zwei idempotenten Uploadversuchen,
weiteren lesenden Requests und einem simulierten Anbieter von zwei Sekunden.
Es fanden keine externen Anbieteraufrufe statt. Die Produktivinstallation war
weder Datenbank noch Ziel und wurde nicht verändert. Währenddessen lief eine
weitere lokale Backendtestserie; die VM war nicht exklusiv reserviert.

- JPEG: 3.990 × 3.990 Pixel, 8.136.284 Byte. Acht Antworten `201`, fünf im
  Test simulierte Wiederholungen nach Überlast, 45 parallele Übersichts-GETs
  mit `200`. Upload-p95 einschließlich Wiederholungen: 7.041 ms. API-Spitze
  216.215.552/367.001.600 Byte, Fotodienst-Spitze 224.735.232/268.435.456
  Byte; beide ohne OOM-Ereignis.
- PNG: dieselbe Pixelzahl, stark komprimierbarer künstlicher RGBA-Inhalt,
  71.098 Byte. Acht Antworten `201`, fünf simulierte Überlastwiederholungen,
  46 parallele Übersichts-GETs mit `200`; Upload-p95 7.750 ms. API-Spitze
  140.955.648/367.001.600 Byte, Fotodienst-Spitze 174.792.704/268.435.456
  Byte; beide ohne OOM-Ereignis.

In beiden Läufen wurden vier simulierte Workeraufträge abgeschlossen und die
Wiederholungen jeweils auf die bestehende Seite beziehungsweise Reservierung
gebunden. Die Messwerte gelten nur für diese einzelnen Abläufe und ergeben
keine Aussage über reale Mobilnetze, andere Fotoformate, Hostlast oder eine
belastbare Anzahl gleichzeitig nutzbarer Familien. Ein produktiver
Rollbacknachweis und eine längere Mischlast unter tatsächlichen Betriebsgrenzen
bleiben offen; der übergeordnete Roadmap-Punkt bleibt daher offen.

## Ergänzung: parallele Ausschnitte, 27.11.2026

Ein eigener lokaler synthetischer Stresstest verwendete ein künstliches JPEG
mit 3.990 × 3.990 Pixeln und acht Threads. Ein Synchronisationspunkt zwang
alle vollständigen Dekodierungen gleichzeitig; der auf 350 MiB begrenzte
Prozess wurde mit `oom-kill` beendet. Dies war ein bewusst verschärfter
Pillow-Mikrotest, keine Messung der Produktions-API oder realer Abrufhäufigkeit.

Der API-Ausschnittspfad verwendet nun denselben nicht wartenden
Synchronisationsplatz wie der synchrone Teil des regulären Fotoimports.
Das vorherige Parsen des Multipart-Requests ist davon nicht umfasst und hat
eine separate Eingangsbegrenzung. Nach erfolgreicher Berechtigungs- und
Revisionsprüfung erhält eine konkurrierende Anfrage bei
belegtem Platz `503` mit `Retry-After`; danach ist eine ausdrückliche
Wiederholung möglich. Der Platz wird auch bei fehlender Datei oder ungültigem
Bild freigegeben. Das betrifft `/figures`, `/regions` und den darauf
aufbauenden Quellenblock-Ausschnitt, nicht alle anderen Bildpfade. Die
Konkurrenzprüfung verwendet ausschließlich künstliche Dateien und überprüft
auch Authentifizierung, Fehler und fehlende Lern-/KI-Nebenwirkungen. Ein
zweiter künstlicher Mikrotest mit einem Platz ließ eine von acht gleichzeitig
gestarteten Berechnungen zu und wies sieben kontrolliert ab; er lief im selben
350-MiB-Limit durch. Der gemeldete einzelne Speicherspitzenwert dieses sehr
kurzen erfolgreichen Dienstes ist nicht verlässlich und wird nicht als
Kapazitätsmessung verwendet.

Die Sicherung gilt pro API-Prozess; die vorhandene Deployment-Unit verwendet
einen Worker. Zusätzliche API-Worker, Profilfotos, andere Bildoperationen,
Produktivlast und die vollständige Aktivierungs-/Rückrollkette sind damit
nicht abgenommen. Der Hauptpunkt bleibt offen; noch kein Release dieser Änderung.

## Ergänzung: parallele Profilfotos, 27.11.2026

Acht künstliche JPEGs mit je 2.828 × 2.828 Pixeln wurden im lokalen
350-MiB-Prozess gleichzeitig dekodiert und vor der Skalierung synchronisiert.
Der bewusst verschärfte Pillow-Mikrotest endete mit `oom-kill`; er bildet keine
reale Benutzerzahl oder vollständige API-Last ab. Mit einem nicht wartenden
Platz bestand ein weiterer isolierter Achtfachtest; genau eine Umwandlung
lief durch, sieben wurden als beschäftigt behandelt. Die sehr kurze Laufzeit
liefert keinen verlässlichen numerischen Speicherspitzenwert.

Profilfoto-Uploads verwenden nun denselben prozesslokalen Platz wie der
synchrone Heftfotoimport und die Quellausschnitte. Die Konto- und
Revisionsparameter werden vor der Reservierung geprüft; bei Überlast erfolgt
`503` mit `Retry-After`, ohne den Uploadschlüssel zu verbrauchen. Künstliche
Tests prüfen erneutes Senden desselben Schlüssels, die Rechteprüfung und
Freigabe bei ungültigen Bildern. Die bestehenden Datenbank-CAS-Rennen werden
separat mit zwei künstlich unabhängigen Verarbeitungsplätzen geprüft, damit
der Test nicht nur die prozesslokale Schranke misst. Mehrere API-Prozesse,
weitere Bildpfade und echte Produktivlast bleiben offen.

## Ergänzung: Eingangsschutz für Profilfoto-Uploads, 27.11.2026

Auch das Einlesen eines Profilfoto-Uploads ist nun durch den vorhandenen
Aufnahmeplatz begrenzt, bevor das Multipart-Formular verarbeitet wird. Die
Sitzung und die ausdrückliche Kontozuordnung werden bereits davor geprüft;
der reguläre Endpunkt prüft sie erneut. Bei belegtem Platz erhält der Client
`503` mit `Retry-After`; derselbe Uploadschlüssel kann anschließend verwendet
werden. Wie bei Heftfotos gelten die bestehenden Zeitgrenzen für langsame
Übertragungen. Lesen und Löschen eines Profilbilds sind nicht betroffen.

Isolierte synthetische Tests prüfen unauthentifizierte und falsch zugeordnete
Anfragen, Überlast, erneutes Senden, langsame Übertragungen und konkurrierende
Datenbankänderungen. Die Begrenzung ist pro Prozess; eine Messung der echten
Produktivlast, weiterer API-Worker und anderer Bildpfade steht aus.

## Ergänzung: gemeinsame Foto- und Profilbildlast, 27.11.2026

Der isolierte Prozesslauf kann mit `CAPACITY_LARGE=1 CAPACITY_AVATAR_MIX=1`
zusätzlich Heftfotos und Profilbilder verschränkt senden. Vier künstliche
Familien senden beide Uploadarten jeweils zweimal mit demselben Schlüssel;
parallel liest ein weiterer Client Übersichten. Das Heft-JPEG misst
3.990 × 3.990 Pixel und 8.136.284 Byte, das künstliche Profil-JPEG
2.828 × 2.828 Pixel. API und Fotodienst liefen mit 350 beziehungsweise
256 MiB cgroup-Limit und einem CPU-Kern; PostgreSQL und Dateien lagen im tmpfs.
Der künstliche Worker wurde erst nach dieser Uploadphase gestartet; es gab
keinen externen Anbieteraufruf.

Zwei Läufe mit parallelen Lesezugriffen lieferten jeweils acht HTTP-201-
Heftfotoantworten und acht HTTP-200-Profilantworten. Es wurden vier Fotos und
vier Profilbilder gespeichert; wiederholte Schlüssel lieferten dieselben
Ergebnisse. Vier beziehungsweise sechs Überlastantworten wurden vom Testclient
ausdrücklich wiederholt; 73 beziehungsweise 80 parallele Übersichtsabrufe
lieferten HTTP 200. Die API-cgroup erreichte Spitzen von 335.958.016 und
299.122.688 Byte, der Fotodienst 225.325.056 und 224.653.312 Byte. Beide
Läufe meldeten keinen OOM-Kill.

Der höhere API-Spitzenwert lässt nur 29,6 MiB bis zum 350-MiB-Limit. Die
Messung ist eine kleine synthetische Stichprobe mit wiederholten Bildern und
belegt weder hinreichende Reserven noch eine sichere Nutzerzahl. Andere
Bildinhalte, mehrere API-Prozesse, gleichzeitig laufende Worker während der
Mischuploadphase, längere Last und ein produktiver Rückweg bleiben offen.

## Ergänzung: gleichzeitiger Worker und früher freigegebene Fotodaten, 28.11.2026

Eine zusätzliche künstliche PostgreSQL-Probe lässt den Worker bereits während
neuer Heft- und Profilfoto-Uploads laufen. Der Test beobachtet einen laufenden
Auftrag in der Datenbank während einer noch aktiven Fotoanfrage und verlangt,
dass diese anschließend HTTP 201 liefert. Er verwendet vier künstliche
Familien, das oben beschriebene 15,9-MP-JPEG, einen verzögerten künstlichen
Anbieter und keine externen Aufrufe. Wiederholte Uploadschlüssel und parallele
Leseanfragen werden geprüft. Zwei Vorherläufe zeigten einmal 358.772.736 Byte
API-Spitze und einmal einen OOM-Kill in der auf 350 MiB begrenzten isolierten
API; dabei lagen Daten und PostgreSQL auf tmpfs. Das ist kein Beleg, dass
unter identischer Benutzerlast auch die produktive Installation ausfällt.

Der Heftfotoimport schließt nun die Multipart-Temporärdatei unmittelbar nach
dem begrenzten Lesen und gibt die gelesenen Rohbytes nach der Normalisierung frei.
Berechtigung, Bildqualität, 16-MP-Grenze, Uploadschlüssel und erneute Prüfung
nach der Umwandlung bleiben erhalten. Zwei künstliche Prüfungen kontrollieren,
dass die Temporärdatei bereits beim Beginn der Normalisierung geschlossen ist,
auch wenn die Bilddaten ungültig sind. Vor der Änderung schlugen sie fehl.
Nach den folgenden Messungen wurde dieselbe Änderung zusätzlich für Profilbilder
umgesetzt und mit eigenen künstlichen gültigen und ungültigen Bildern geprüft.
Der Empfang vom Fotodienst vermeidet außerdem eine vollständige Kopie des
Antwortpuffers und die zusätzliche Kopie beim Prüfen des JPEG-Ausschnitts.
Der Protokolltest prüft fragmentierten Empfang und abgebrochene Antworten;
Bildinhalt, Formatprüfungen und Begrenzungen bleiben unverändert.

Ein anschließender tmpfs-Lauf mit dem verschärften Überlappungsnachweis
bestand ohne OOM; die API erreichte 341.741.568 Byte. Ein separater Lauf mit
synthetischem DATA_DIR auf lokaler Platte bestand ebenfalls ohne OOM, erreichte
aber 367.001.600 Byte – exakt das 350-MiB-Limit – und meldete zwei
`memory.events:max`-Ereignisse. Dabei wurden rund 74 MB Dateicache und rund
4 MB Shared Memory am beobachteten Maximum erfasst. Cache ist grundsätzlich
rückgewinnbar; aus dieser Stichprobe lässt sich dennoch keine belastbare
Speicherreserve ableiten. Beide Läufe benutzten einen künstlichen verzögerten
Worker, systemd-Speicherlimits und einen CPU-Kern. Beim Plattenlauf waren elf
explizite Überlastwiederholungen in der Mischphase erforderlich.

Ein weiterer Plattenlauf nach der Profilbildänderung, aber vor der Änderung
des Empfangspuffers, bestand ohne OOM. Er verzeichnete 166 `max`-Ereignisse
und ein kurzzeitig vom Kernel gemeldetes Maximum von 367.321.088 Byte; das
eingestellte Limit betrug weiterhin 367.001.600 Byte. Solche kurzzeitigen
Überschreitungen sind keine zusätzliche fest zugesicherte Kapazität.
Nach der Anpassung des Empfangspuffers bestand auch ein weiterer Plattenlauf;
die API meldete 162 `max`-Ereignisse, keinen OOM und eine vorübergehende
Spitze von 367.091.712 Byte. Zehn ausdrückliche Überlastwiederholungen waren
in der Mischphase erforderlich. Dies belegt trotz geringerer Kopien keine
ausreichende Speicherreserve und ist kein direkter Vorher-nachher-Benchmark.

Die frühere Freigabe reduziert die Lebensdauer doppelter Fotodaten, beweist
aber keine dauerhafte Vermeidung von OOM. Längere und anders zusammengesetzte
Last, mehrere API-Prozesse, tatsächliche Produktivlast sowie Aktivierung und
Rückweg sind weiterhin offen. Der zugehörige Roadmap-Hauptpunkt bleibt offen.

## Ergänzung: schreibgeschützte JPEG-Sicht, 28.11.2026

Die API verwendet den validierten Antwortpuffer des isolierten Fotodienstes
nun als schreibgeschützte Sicht, um ihn direkt zu hashen und zu speichern.
Die bisherige vollständige `BytesIO`-Kopie während das Eingabefoto noch im
Speicher ist entfällt. Größenprüfung, Bildvalidierung, erneute Autorisierung
und Upload-Idempotenz bleiben unverändert. Künstliche Tests kontrollieren
unter anderem parallele und ungültige Antworten sowie die Freigabe der Puffer.

Eine künstliche 9.437.187-Byte-Pufferprobe ergab bei `tracemalloc` 2.284 Byte
zusätzliche Python-Spitzenallokation gegenüber 9.438.069 Byte für den bisherigen
`BytesIO`-Schritt. Diese Mikroprobe erfasst nicht den Prozess oder Kernelcache.
Ein zusätzlicher isolierter Lauf mit vier künstlichen Familien, 15,9-MP-Fotos,
Profilbild-Mischlast, laufendem künstlichem Worker, PostgreSQL und temporären
Dateien auf lokaler Platte erreichte einen API-cgroup-Spitzenwert von
353.894.400 Byte bei 350 MiB Limit, ohne `max`- oder OOM-Ereignis. Alle acht
Heft- und acht Profilbildanfragen der Mischphase waren nach 15 ausdrücklichen
Überlastwiederholungen erfolgreich; 149 begleitende GETs ergaben HTTP 200.
Es gab keine externen Anbieteraufrufe. Ein einzelner Lauf und die Mikroprobe
sind kein kontrollierter Vorher-nachher-Vergleich und keine Kapazitätsfreigabe.

Ein weiterer Lauf mit Pufferänderung **und** neuem Integritätsabgleich der
Duplikatfotos bestand ebenfalls ohne OOM. Die API meldete dabei einen
kurzzeitigen Spitzenwert von 367.308.800 Byte bei `memory.max` 367.001.600
Byte sowie 164 `max`-Ereignisse; der Kernel kann kurzzeitig höhere Werte
melden. Alle acht Heft- und acht Profilbildanfragen der Mischphase waren nach
17 ausdrücklichen Überlastwiederholungen erfolgreich, ebenso 216 begleitende
GETs. Die einzelne Probe bestätigt keine dauerhafte Speicherreserve oder
Kapazitätsfreigabe.

Nach der Umstellung des Duplikat-Hashabgleichs auf zwei begrenzte,
ungepufferte Lesedurchläufe ergab ein weiterer isolierter Mischlastlauf eine
API-Spitze von 367.001.600 Byte und acht `max`-Ereignisse, ohne OOM. Die acht
Heft- und acht Profilbildanfragen waren nach neun ausdrücklichen
Überlastwiederholungen in dieser Phase erfolgreich; 109 begleitende GETs
ergaben HTTP 200. Der API-Spitzenwert lag damit erneut am Limit. Auch diese
Einzelprobe ist keine Freigabe oder ein kontrollierter Vorher-nachher-Vergleich.
