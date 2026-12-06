# MediaExplorer: widersprüchliche YouTube-Metadaten

**Datum:** 06.12.2026 · **Ausführung:** Sveni · **Ausgangscommit:** `7ca93aa4`

Der vorbereitende Adapter bleibt ohne Netzwerkzugriff. Er weist nun
Metadatensätze ab, die als öffentlich und verarbeitet gekennzeichnet sind,
aber zugleich ein Fehler-, Ablehnungs- oder Planungsmerkmal enthalten.
Laufzeiten akzeptieren weiterhin nur die begrenzte ISO-8601-Teilmenge des
Adapters, nun ausdrücklich mit ASCII-Ziffern. Elfstellige angeforderte IDs,
Status, Region und Altersklassifikationen bleiben separat geprüft.
Ein gültiger Datensatz ist weiterhin nur ein ungeprüfter Kandidat.

Google trennt fehlgeschlagene oder abgelehnte Uploads vom verarbeiteten
Zustand und dokumentiert `publishAt` als Planung privater, bisher
unveröffentlichter Videos. Der Adapter schließt solche widersprüchlichen
Kombinationen vorsorglich aus. Die [Ressourcenreferenz für Videos][resource]
beschreibt Status und Dauer. Ein öffentlicher kanonischer Link garantiert
keine Wiedergabe im eingebetteten Player. Die [Entwicklerrichtlinien][policies]
behandeln Einbettung und „Made for Kids“ gesondert. Weder dieses Merkmal noch
die Abwesenheit einer Alterskennzeichnung ersetzt redaktionelle Freigabe.

Vier künstliche Regressionen (Fehlergrund, Ablehnungsgrund, Planung und
Nicht-ASCII-Ziffern) schlugen vor der Korrektur erwartungsgemäß fehl.
Danach bestanden jeweils 31 gezielte Fälle auf SQLite und isoliertem
PostgreSQL 16 in
[`test_media_youtube_metadata.py`](../backend/tests/test_media_youtube_metadata.py).
Die Prüfung verwendete weder ein externes API-Konto noch einen Schlüssel,
echte API-Daten, private Kinderinhalte oder einen Medienimport.
Produktionsfreigabe, Quoten- und Fristensteuerung, tatsächliche Inhaltsprüfung
und Kinderoberfläche sind nicht durch diese Prüfung nachgewiesen.

[resource]: https://developers.google.com/youtube/data/reference/rest/v3/videos
[policies]: https://developers.google.com/youtube/terms/developer-policies
