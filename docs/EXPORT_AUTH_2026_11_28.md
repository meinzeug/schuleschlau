# Berechtigung bei Familien- und Kinderexport

In künstlichen PostgreSQL-Tests konnte ein Gastelternteil einen Export starten,
während der Erstellung des Archivs entfernt werden und anschließend trotzdem
das vollständige ZIP erhalten. Auch ein Sitzungswiderruf oder eine Änderung
der Mitgliedsrolle konnte nach Beginn des Exports erfolgen; beim Familienexport
ist die Rolle für die nur Inhabern zugänglichen Bestellbelege relevant.

Das Archiv entsteht weiterhin ohne lang gehaltene Kindersperren. Vor dem
Auditcommit und der Freigabe der fertigen Datei werden Benutzer, Sitzung,
dieselbe Mitgliedschaft und deren ursprüngliche Rolle sowie die im Archiv
enthaltenen Kinder und der Familienstatus erneut geprüft und kurz gesperrt. PostgreSQL verwendet
nicht wartende Sperren; ein konkurrierender Entzug oder eine Löschung führt
gegebenenfalls zu einem kontrollierten Konflikt und das temporäre ZIP wird
entfernt. SQLite erhält vor der Prüfung seine Schreibsperre. Die Entscheidung
ist bis zum Auditcommit serialisiert; ein bereits danach zum Streaming
freigegebenes Archiv kann ein späterer Entzug nicht zurückholen.

Künstliche PostgreSQL-Tests prüfen Familien- und Kindexport mit und ohne Fotos,
Mitgliedschaftsentzug, Sitzungswiderruf, Rollenänderung, Familienablauf und Kinderlöschung in
beiden Reihenfolgen. Sie verwenden weder produktive Daten noch echte Fotos.
