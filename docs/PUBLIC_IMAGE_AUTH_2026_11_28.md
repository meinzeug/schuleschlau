# Bildkatalog: Zugriffswechsel während der Vorbereitung

Der Bildauftrag konnte nach erfolgreicher Anmeldung auf die Sperre einer
Lernrunde warten. Wurde die Sitzung währenddessen widerrufen, reservierte der
Start anschließend trotzdem noch einen Auftrag. Der Worker prüfte die
Berechtigung vor einem Anbieteraufruf erneut, aber schon der Auftrag und seine
Reservierung waren nach dem Widerruf unerwünscht. Eine künstliche
PostgreSQL-Probe reproduzierte HTTP 202 vor der Änderung.

Der Start sperrt jetzt nach Lernrunde und Kind auch Benutzer und Sitzung über
den bestehenden nichtblockierenden Prüfpfad. Danach werden zwischengespeicherte
ORM-Daten verworfen und Lernrunde, Familie und Schreibrechte vor Katalogzugriff
oder Reservierung erneut geprüft. Der Konto-, Sitzungs- und Kindersperrvertrag bleibt
bis zum Abschluss der Transaktion bestehen; eine konkurrierende Sperre führt
zum bewussten Wiederholungsweg.

Eine zusätzliche künstliche PostgreSQL-Probe zeigte, dass eine direkte
Kontodeaktivierung nach der alleinigen Sitzungssperre noch parallel committen
konnte. Der bestehende Tutor-Guard nimmt deshalb vor der Sitzungssperre eine
nichtblockierende `User`-Lesesperre, die eine gleichzeitige Statusänderung
serialisiert. Ein bereits von einer Kontoänderung gehaltener Benutzer wird mit
HTTP 409 statt wartend behandelt; dadurch entsteht keine neue User-/Session-
Sperrreihenfolge. Diese Probe simuliert die Statusänderung direkt in der
Testdatenbank, keinen vollständigen Admin-Oberflächenablauf.

Die unabhängig reservierte KI-Bildprüfung hatte denselben Kontowettlauf
sowohl beim Anlegen des Prüfauftrags als auch nach der Anbieterantwort vor
dem Speichern des Urteils. Beide Pfade verwenden nun ebenfalls den bestehenden
Benutzer-/Sitzungs-Guard. Bei einer bereits gehaltenen Benutzersperre wird
nicht gewartet; im Ergebnisfall bleibt eine bereits gemeldete Anbietergebühr
erhalten und das Urteil unveröffentlicht. Vier künstliche PostgreSQL-Rennen
prüfen Reservierung, Ergebnisablage, Sperrkonflikt und Kostenverhalten.

Die GET-Auslieferung prüft die Berechtigung beim Abruf und bindet das Bild an
die aktuelle öffentliche Katalogfassung und den gespeicherten Bildhash.
Eine bereits laufende HTTP-Antwort lässt sich durch einen späteren Widerruf
nicht zurückholen; diese Feststellung ist keine Zusicherung einer atomaren
Sperre aller Leseantworten gegen jede parallele Kontoänderung.

Isolierte PostgreSQL-Tests ändern Sitzung oder Familienberechtigung während
des Wartens, jeweils mit und ohne bereits vorhandenes öffentliches Bild. Sie
prüfen, dass weder ein neuer Auftrag noch eine Reservierung entsteht. Ein
weiterer künstlicher Test löscht das ursprünglich zugeordnete Kinderkonto über
den regulären Endpunkt: Seine private Runde und sein Bildauftrag verschwinden;
ein anderes berechtigtes Kind kann das ausschließlich aus öffentlicher
Kataloggrundlage erzeugte Bild weiterhin nutzen. Bildinhaltsprüfung und
Katalogrechte bleiben davon getrennt. Es wurde kein realer Anbieter aufgerufen.

Ein weiteres PostgreSQL-Rennen mit zwei künstlichen Familien reproduzierte
einen Deadlock: Der neue Prüfauftrag sperrte Provider vor der gemeinsamen
Bildprüfungszeile, der fertige Prüfauftrag für seine Kostenbuchung dieselben
Zeilen in umgekehrter Reihenfolge. Das betraf explizite Anforderungen ebenso
wie den automatischen Aufruf nach Bildgenerierung. Beide Anforderungen sperren
nun die Bildprüfungszeile vor dem Provider, wie der Ergebnisworker. Die Route
und die Familienrechte werden nach dem Warten erneut geprüft. Ein vorhandenes
Prüfurteil bleibt wiederverwendbar, ohne zweiten Auftrag oder zweite
Reservierung. Vier künstliche PostgreSQL-Rennen prüfen beide Aufrufer, die
erhaltene Abrechnung sowie einen während des Wartens aktivierten Notstopp.
Sie belegen diesen Ablauf, keine allgemeine Deadlockfreiheit. Für diese Tests
wurden kein Bildanbieter aufgerufen und keine echten Kinderdaten verwendet.

Auch der tatsächliche Unterbrechungs-Reaper wurde parallel zu einem
Bildprüfungsabschluss getestet. Vor der Korrektur sperrte er Auftrag vor
Kostenbeleg, während der Reviewworker zuerst den Kostenbeleg und danach den
Auftrag schrieb; PostgreSQL meldete einen Deadlock. Erfolgs- und Fehlerpfad
sperren den Auftrag nun nach Lernrunde und Kind, aber vor Reviewzeile und
Kostenbeleg. Gewinnt der Reaper während der Wartezeit, wird der Auftrag nicht
wiederbelebt und kein spätes Urteil veröffentlicht. Eine gültige späte
Anbieterkennung und ein Kostenhinweis bleiben für die spätere Abrechnung
erhalten; ohne verifizierten Preis bleibt die Reservierung bestehen. Die
Prüfung verwendete ausschließlich künstliche Providerergebnisse.

Die eigenständige Bildgenerierung zeigte denselben Reaper-Deadlock in einer
zweiten PostgreSQL-Reproduktion. Auch dort sperren Erfolgs- und Fehlerpfad
nach Lernrunde/Kind den Auftrag vor Build und Kostenbeleg. Vier weitere
Parallelitätstests prüfen erfolgreichen und fehlerhaften Bildabschluss sowie
den Vorrang des Reapers während wartender Kindersperre. In letzterem Fall
werden weder Auftrag noch Bild wiederbelebt; die unbekannte Reservierung und
eine gültige späte Generation-ID mit Kostenhinweis bleiben erhalten.

Für den Bildgenerierungsabschluss wurde zusätzlich ein Zeitfenster zwischen
letzter Berechtigungsprüfung und Commit reproduziert: Ein Konto konnte dort
bereits deaktiviert werden. Nach Lernrunde, Kind und Auftrag sperrt der
Ergebnisworker nun auch Benutzer und Sitzung ohne Warten und prüft danach die
Berechtigung frisch. Eine bereits gehaltene Kontosperre verwirft das Bild,
erhält aber einen schon gemeldeten Preis. Vier künstliche PostgreSQL-Rennen
prüfen Benutzer- und Sitzungsänderungen vor dem Commit sowie Konflikte mit
bereits gehaltenen Sperren. Ein Widerruf nach Versand kann den bereits
erfolgten Anbieteraufruf nicht zurückholen.

Auch ein Betreiberentzug nach der bisherigen letzten Providerprüfung konnte
vor dem Bildcommit stattfinden; ein künstlicher PostgreSQL-Test zeigte, dass
der Bildauftrag trotzdem als abgeschlossen gespeichert wurde. Für die
Bildgenerierung und die unabhängige Bildprüfung sperrt der Worker nun nach
der Ergebnis- und Quellenprüfung die Provider- und Installationszeilen kurz
ohne Warten und kontrolliert die reservierte Modellrevision und die aktuelle
Datenschutzfreigabe erneut. Gewinnt der Betreiberentzug oder ist eine Zeile
belegt, bleibt das Ergebnis unveröffentlicht; ein bekannter Providerpreis
wird im Fehlerabschluss verbucht. Gewinnt der Abschluss die Sperren, wartet
die Betreiberänderung bis zum Commit. Zwölf künstliche PostgreSQL-Rennen
prüfen beide Reihenfolgen und belegte Sperren für beide Bildpfade. Die
Sperren werden nicht während der Netzwerkanfrage gehalten; ein Entzug kann
einen bereits ausgelösten Aufruf nicht rückwirkend verhindern.

Die Abschlussprüfung bindet den Kostenbeleg auch an die Auftragsfamilie und
die zur gleichen Providerrevision gehörende Reservierung. Wird dort eine
Abweichung erkannt, werden weder Bild noch Urteil veröffentlicht. Der Beleg
wird zur administrativen Klärung isoliert; ein gemeldeter Anbieterpreis bleibt
als unverbuchter Hinweis erhalten. USD- und EUR-Buckets bleiben unverändert,
ein automatischer oder manueller Preisabgleich darf die Isolation nicht umgehen.
Die Betreiberansicht zeigt ungeklärte Fälle auch außerhalb des Berichtszeitraums.

Der ursprüngliche Haltebetrag ist nicht sicher rekonstruierbar: Routenobergrenze
und tatsächliche Reservierung können voneinander abweichen; ein unveränderlicher
Einzelbeleg für den ursprünglichen Betrag fehlt. Die Isolation korrigiert weder
frühere Schäden noch solche, die außerhalb dieser Abschlussprüfung auftreten.
Für eine bilanzielle Korrektur müssen unabhängige Belege herangezogen werden.

Familien- und Kinderexport ordnen Kostenbelege über das tatsächlich zur Familie
gehörige Kind zu, nicht über die im Beleg möglicherweise beschädigte Familien-ID.
Eine abweichende Fremd-ID wird im Export nicht offengelegt. Der Kinderexport
enthält seine eigenen Kostenbelege unter `ai_cost_receipts`. Isolierte
PostgreSQL-Tests mit zwei künstlichen Familien prüfen sowohl Exportrechte als
auch das Löschen von Bild- und Bildprüfungsaufträgen. Gemeinsame öffentliche
Bilder bleiben erhalten. Die bestehende 90-Tage-Frist für Usage und die
Kinderlöschung entfernen auch quarantänisierte Belege: Die Warnung ist daher
nicht unbegrenzt verfügbar. Diese Änderung verlängert keine Speicherfrist und
ersetzt keine rechtzeitige administrative Klärung oder unabhängige Finanzbelege.
Die Admin-Kostenansicht nennt die 90-Tage-Frist und zählt ungeklärte Belege,
die innerhalb von sieben Tagen verfallen oder bereits fällig sind. Diese reine
Anzeige verändert weder die Löschfrist noch einen Saldo.

Ein eigener PostgreSQL-Gegenlauf hält eine künstliche Bildanbieterantwort bzw.
Bildprüfungsantwort fest, löscht das Kind und lässt die Antwort danach zurück.
Kein spätes Bild oder Urteil wird veröffentlicht. Der an das Kind gebundene
Usage-Beleg und Auftrag sind allerdings bereits kaskadiert gelöscht; der späte
gemeldete Preis wird nicht gebucht und die alten Bucket-Werte bleiben bestehen.
Das gilt auch für korrekte, nicht manipulierte Reservierungen. Die Tests zeigen
kein Verhalten echter Anbieter und keine vollständige Prüfung anderer Jobarten.

Ein möglicher Folgeentwurf braucht einen vor dem Netzaufruf dauerhaft und genau
einmal angelegten, knapp befristeten betriebsbezogenen Abrechnungsbeleg mit
unabhängigem zufälligem Auftragsschlüssel, tatsächlichem globalem Haltebetrag,
Preisstatus und getrenntem Löschpfad. Beim Löschen müsste die Personenbindung
atomar getrennt werden; ein späteres Ergebnis oder die Wiederaufnahme nach
Absturz dürfte den globalen Saldo einmalig aktualisieren, aber keine Familien-,
Kinder-, Material-, Sitzungs- oder Provider-Generierungskennung übernehmen.
Unbekannte Preise und nicht rekonstruierbare Haltebeträge bleiben ausdrücklich
ungeklärt. Der Entwurf erfordert eine eigene Speicherdauer, rechtliche Prüfung,
Migrations- und Löschjournal-/Restore-Regeln sowie PostgreSQL-Rennen gegen
Löschung, Reaper, Doppelantwort und Absturz. Ein zufälliger Schlüssel allein
beweist keine Anonymität; Korrelationen mit Protokollen oder Anbieterbelegen
müssen gesondert ausgeschlossen werden. Bis dahin wird weder ein fehlender Preis
als null ausgewiesen noch ein individueller Beleg über Löschungen hinaus still
weiter gespeichert.
