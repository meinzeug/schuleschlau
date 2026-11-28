# Private Heftbilder: Berechtigung nach dem Lesen

Ein künstlicher PostgreSQL-Gegenlauf zeigte, dass ein bereits widerrufener
Elternzugang nach einem verzögerten Dateilesen das vollständige Heftfoto noch
erhielt. Dieselbe Struktur betraf Ausschnitte nach Index und Blockkennung.

Die drei Abrufe lesen und verarbeiten Bilder weiterhin ohne langfristig
gehaltene Berechtigungssperren. Vor Freigabe der Antwort werden Sitzung,
Benutzer, Kind, Familie und Material erneut geprüft und kurz nicht wartend
gemeinsam lesend gesperrt; parallele Bildabrufe desselben Kontos bleiben möglich.
Pfad, Quellenrevision und gespeicherter Bildhash müssen zum
ursprünglichen Stand passen; für Ausschnitte gelten zusätzlich die tatsächliche
Geometrie und gegebenenfalls die vollständige Blockkennung. Ist ein Bildhash
vorhanden, werden die gelesenen Bytes mit ihm verglichen. Historische Seiten
ohne Bildhash lassen sich darüber nicht auf Dateiveränderungen prüfen.
SQLite verwendet vor der Prüfung eine kurze Schreibsperre. Die Entscheidung
wird vor dem Übertragen der Bildbytes committet; eine bereits freigegebene
Antwort kann ein späterer Widerruf nicht zurückholen.

Synthetische PostgreSQL-Rennen prüfen Sitzungs- und Mitgliedschaftsentzug in
beiden Reihenfolgen sowie konkurrierende Änderungen von Quellenrevision,
Pfad, Ausschnitt und Blockkennung. Vorhandene Foto- und Quellenregressionen
werden auf PostgreSQL und SQLite ausgeführt. Keine echte Heftseite oder KI
wurde für diese Prüfungen verwendet.
