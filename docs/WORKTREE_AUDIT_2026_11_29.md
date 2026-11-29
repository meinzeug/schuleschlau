# Bestandsaufnahme älterer Arbeitsverzeichnisse

Stand: 29.11.2026, Vergleich mit `origin/main` `0a5ce1b7`. Diese Bestandsaufnahme ist keine Funktions- oder Sicherheitsabnahme. Es wurden weder Arbeitsverzeichnisse gelöscht noch Dateien zurückgesetzt.

Von 268 registrierten Arbeitsverzeichnissen existierten 111. 157 waren als nicht mehr vorhanden registriert. Bei der ersten Statusabfrage meldeten 14 vorhandene Verzeichnisse Änderungen; zehn Abfragen liefen in ein Zeitlimit. Eine erneute Prüfung ohne unversionierte Dateien fand in einem dieser zehn weitere Änderungen. Sechs Abfragen blieben im Zeitlimit; drei zeigten für versionierte Dateien keine Änderungen, wobei unversionierte Dateien damit nicht geprüft sind.

## Alte Hauptarbeitskopie

`/home/dennis/schulpilot` liegt 902 Commits hinter dem Vergleichsstand. Die beiden lokalen Änderungen in `app/pubspec.yaml` und `backend/schulpilot/__init__.py` setzen Version 1.38.59 auf 1.38.52 zurück; auf `main` steht bereits 1.38.176. Diese Änderungen dürfen nicht in ein aktuelles Release übernommen werden.

## Historische Funktionsarbeitsstände

Die folgenden Verzeichnisse enthalten nicht eingecheckte Änderungen, beruhen auf älteren Commits und überschneiden sich erheblich. Repräsentative Module sind auf `main` vorhanden; ein Vergleich der zusätzlich eingefügten Zeilen fand bei der Mehrheit Entsprechungen. Das ist nur ein Indiz, kein Beweis für vollständige semantische Identität oder erfolgreiche Funktionstests.

| Verzeichnis unter `~/.codex/worktrees/` | Inhalt und Bewertung |
| --- | --- |
| `admin-user-management/schulpilot` | Eltern-/Kinderkontenverwaltung im Adminbereich; entsprechende Backend- und UI-Module sind auf `main`. Vier Dateien sind bytegleich, weitere sind später verändert. |
| `commerce-launch-30-day/schulpilot` | Testphase und Anmeldung; Module für Testphase, Konten und Bezahlung sind auf `main`. Alte Änderungen zu Anbietern nicht ungeprüft übernehmen. |
| `curriculum-visual-labs/schulpilot` | Lehrplan, interaktive Lernlabore und Erinnerungen; entsprechende Module und 24 exakt gleiche Dateien auf `main`. |
| `generated-learning-assets/schulpilot` | gemeinsame erzeugte Lernmedien; entsprechende Module auf `main`; Dokumentation und einige Dateien weichen ab. |
| `package-output-repair/schulpilot` | Transport und Prüfung von KI-Paketausgaben; entsprechender Transport auf `main`. |
| `package-transport-repair/schulpilot` | Transport und Klassenarbeiten; entsprechender Transport und Klassenarbeitsmodule auf `main`. |
| `parent-goal-reminders/schulpilot` | Eltern-Erinnerungen bei Lernzielen; entsprechende Module auf `main`. |
| `profile-admin-integration/schulpilot` | Sammelstand aus Verwaltung, Lehrplan, Lernlaboren und anderen obigen Arbeiten; 28 Dateien sind bytegleich zu `main`, der Rest weicht teilweise ab. Nicht zusätzlich neben seinen Einzelständen zusammenführen. |

Gleiche Dateinamen oder Zeilen zählen nicht als Beweis, dass jede ursprüngliche Idee fachlich vollständig umgesetzt ist. Alte Migrationsnummern, Anbieter- oder Datenschutzregeln und spätere Bugfixes müssen bei jeder gezielten Übernahme gegen die aktuelle Architektur geprüft werden. Kein vollständiger Altstand sollte über das heutige `main` kopiert werden.

## Weitere Funde

- `~/.local/share/schulpilot-operations/worktrees/terra-compact-eval-20261107` enthält zwei veränderte Dateien für einen ausdrücklich isolierten bezahlten Terra-Modellversuch; insbesondere wird dort die lokale Tokenobergrenze angehoben. Das ist kein freigegebener Produktivwechsel.
- `/tmp/schuleschlau-auth2-960` enthält einen unversionierten synthetischen Parallelitätstest zum Widerruf einer Kindersitzung nach Verlust von Elternrechten. Ein Test mit diesem Dateinamen existiert auf `main` nicht. Seine Aussage, Aktualität und Ausführbarkeit müssen vor Übernahme geprüft werden; daraus folgt noch kein nachgewiesener Sicherheitsfehler.
- `/tmp/schuleschlau-ci-fixture-fix-1128` enthält eine unversionierte künstliche Flutter-Vorschau für eine Hausaufgaben-Rückfrage. Sie ist ein lokales Vorschauwerkzeug, kein erkennbares fehlendes Produktfeature.
- `/tmp/schuleschlau-replay-regression-982`, `/tmp/schuleschlau-source-race-before-982` und `/tmp/schuleschlau-status-malformed-baseline-982` enthalten einzelne geänderte beziehungsweise unversionierte Regressionstests. Sie müssen einzeln auf zusätzlichen Testwert und Kompatibilität geprüft werden.
- Der unfertige Ansatz für eine variable Anzahl gezielter Anschlussaufgaben wurde separat auf `codex/anschlussrunden-prototyp-20261129` gesichert und ist nicht freigegeben.

## Empfohlenes weiteres Vorgehen

Zuerst die sechs nicht abgeschlossenen Statusprüfungen und unversionierte Dateien in den drei nur eingeschränkt geprüften Verzeichnissen erfassen. Danach die noch nicht vorhandenen oder abweichenden Tests gezielt gegen das aktuelle `main` ausführen und nur bei zusätzlichem Nutzen sowie nach Prüfung übernehmen. Dokumentation und einzelne Funktionsunterschiede thematisch prüfen; Änderungen niemals pauschal aus Altständen übernehmen. Erst danach Arbeitsverzeichnisse und nicht mehr benötigte Git-Registrierungen bereinigen. Persönliche Daten, Schlüssel, Testdatenbanken und lokale Zugangsdaten dürfen nicht in Git oder Diagnoseberichte gelangen.

## Bereinigung am 29.11.2026

Die 157 Git-Verwaltungseinträge für nachweislich nicht mehr vorhandene Worktrees wurden mit `git worktree prune` entfernt. In der alten Hauptarbeitskopie wurden ausschließlich die beiden oben dokumentierten Versionsrücksetzungen verworfen; die Arbeitskopie selbst bleibt unverändert auf ihrem alten Commit. Alle vorhandenen historischen Arbeitsverzeichnisse und ihre Änderungen bleiben erhalten.

Der isolierte SQLite-Probelauf des alten Kindersitzungs-Tests zeigte beim ersten Fall einen Fehler beziehungsweise ein Wartezeitproblem; der Lauf wurde abgebrochen. Das belegt weder eine Sicherheitslücke noch die Korrektheit des Tests. Die Datei bleibt für eine gezielte Untersuchung mit PostgreSQL und der aktuellen Sperrreihenfolge erhalten. Der Terra-Test und die nicht abschließend geprüften Worktrees bleiben ebenfalls unangetastet. Es wurde kein historischer Funktionsstand pauschal integriert oder gelöscht.
