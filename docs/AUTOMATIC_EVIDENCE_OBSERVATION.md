# Private Evidenzbeobachtung bei automatisch vorbereiteten Etappen

Bei neuen automatischen `study_block`-Aufträgen wird der datensparsame,
fach- und kindgebundene Marker unmittelbar vor und nach dem Anbieteraufruf
verglichen. Eine festgestellte Änderung verwirft die erzeugte Etappe; der
reguläre Kostenbeleg bleibt erhalten. Es folgt kein automatischer Wiederholungsaufruf.
Manuell angeforderte Etappen und ältere Aufträge ohne Kennzeichen behalten ihren
bisherigen Ablauf. Der Marker enthält weder Antwort- noch Aufgabentexte und
wird nur als interne Job-Payload gespeichert, nicht an den Anbieter oder an
API-Clients ausgegeben. Der Aufbewahrungszeitraum entspricht dem des Jobs.

**Grenze:** Der Vergleich ist eine Best-Effort-Beobachtung, keine atomare
Vollständigkeits- oder Aktualitätsgarantie. Nicht alle Antwortpfade sperren das
Kind; eine Antwort kann deshalb zwischen Vergleich und Commit entstehen. Die
Marker-Metadaten werden in einer einzelnen SQL-Anweisung gelesen; bei
PostgreSQL `READ COMMITTED` sieht diese Anweisung einen konsistenten
Statement-Snapshot. Das ersetzt weder eine transaktionsübergreifende Version
noch eine Sperre bis zur Veröffentlichung. Der Marker ist weder ein
Beherrschungsurteil noch ein sicherer Hinweis beim späteren Start. Dafür ist ein einheitlicher, atomar aktualisierter
kind-/fachgebundener Evidenzversionszähler über sämtliche Antwort-, Hilfe- und
Korrekturpfade nötig. Dieser muss auch Revisionen, Löschungen, Migrationen und
parallele Transaktionen abdecken. Bewusst keine Sperre aller historischen
Units und keine Änderung oder Überschreibung vorhandener Antworten.

## Inventar der Evidenz- und Sperrpfade (Stand 28.11.2026)

| Pfad | Veränderung und Sperrung | Konsequenz für einen künftigen Zähler |
|---|---|---|
| `learning.answer`, `get_unit` | Antworten und Replays sperren Unit, danach Child und prüfen die Sitzung erneut. | Reguläre Antworten serialisieren damit gegen die Veröffentlichung; ein vollständiger Zähler und alle anderen Schreibpfade bleiben offen. |
| `learning.start`, `pause`, `heartbeat`, `introduction`; `learning_controller.defer_round`, `restore_round`, `skip_question` | Unit und Child werden gesperrt; nach dem Warten werden Sitzung, Rolle und Kinderzugang erneut geprüft. | Bewahrt bestehende Antworten und Entscheidungen bei abgelehnten Anfragen. Bedienung und Lernzeit sind für sich kein fachlicher Nachweis; die übrigen Rückmeldungs- und Entscheidungswege sind separat zu prüfen. |
| `learning.open_feedback_explanation`, `acknowledge_feedback`, `begin_feedback_recovery`, `acknowledge_recovered_feedback` | Schreiben Rückmeldungsmarker erst nach Unit → Child und erneuter Zugangsprüfung. | Alter Bestätigungsweg und ausdrückliche Wiederaufnahme bleiben getrennt. Kein Nachweis, dass unsichere Altbestände nachträglich in eine eindeutige Reihenfolge gebracht wurden. |
| `learning.hint`, `learning.explanation`, `learning_tips` | Hinweise, ihre Replays und explizit geöffnete Erklärungen sperren Unit und Child und prüfen die Sitzung erneut; Lerntipp-Interaktionen prüfen die handelnde Sitzung und den Zugang nach Child-Sperre neu. | Lerntipp-Interaktionen prüfen nach der Kindersperre auch das Konto, die Sitzung und aktuelle Rechte; ein Linkaufruf zählt nicht als Antwort. Übrige Hilfen und geänderte Unterstützungssemantik bleiben separat zu prüfen. |
| `assessments.recheck` über `learning.recheck_answer` | Unit zuerst, anschließend Child; User und Session werden mit dem bestehenden nicht wartenden User→Session-Schutz erneut geprüft. Neuer revisionsgebundener `AttemptAssessment` und aktualisierter Ausgangsversuch stehen in derselben Transaktion. | Genau einmal pro neuer Nachbewertung erhöhen; vorhandene Nachprüfung ist Replay. |
| `schulbuddy.process` / `record_help` | Betroffene laufende Units sortiert vor Child sperren; Erklärung als Hilfsaktivität, keine alten Antworten umschreiben. | Alle betroffenen Fachschlüssel sortiert behandeln; Marker-Version 2 beobachtet auch die Aktivitätsmetadaten von `explanation`, nicht deren Text. |
| `learning_entry.remember_generated` / `QuestionCompetence` | Zuordnung von Aufgaben zu versionierten Kompetenzen beim Erzeugen der Unit. | Änderungen oder Löschung vorhandener Bindungen für bereits beantwortete Aufgaben beachten; neue unbeantwortete Units sind kein Leistungsnachweis. |
| `materials.confirm`, `lock_material_units`, `delete_material` | Beteiligte Units in ID-Reihenfolge vor Child. Bestätigung prüft User und Session nicht wartend erneut und bricht bei neu hinzugekommener Unit ab, statt sie nach Child zu sperren. Einzel- und Mehrfachlöschung prüfen neu verknüpfte Units erneut. | Alte und neue Fachschlüssel bei Fachwechsel berücksichtigen; weitere Lösch- und Restorepfade bleiben zu prüfen. |
| `worker` Aufbewahrung / Löschung und `unit_erasure` | Löschung alter Units samt abhängigen Antworten bzw. separater Aktivitäten; bestehendes Löschjournal wird fortgeführt. | Dieselbe deterministische Sperrordnung, atomare Zähleränderung und Restore-/Journalbehandlung nachweisen; nicht nur die normalen API-Pfade instrumentieren. |
| `grades.priorities`, `learning_progress.read_ledger`, `learning_guidance.strategies` | Strategie nutzt aktuelle Notenprioritäten und die jüngsten zwei belegten Runden je Fach; Lesepfade erzeugen keine Nachweise. | Notenrevision und sämtliche dort genutzten Zustände gesondert bewachen. Marker/Zähler allein belegen keine vollständige strategische Aktualität. |
| `study_path.process` | Erst Payload/Beobachtung, Anbieteraufruf ohne DB-Sperre; nachher Child-Sperre, erneute Prüfungen, Marker-Vergleich und neue Unit in einer Transaktion. | Reguläre Antworten, Hinweise und Erklärungen nehmen nun dieselbe Child-Sperre. Noch nicht entsprechend abgesicherte Evidenzschreibpfade können die Beobachtung weiterhin nach dem Vergleich verändern. |

Dieses Inventar ist eine Arbeitsgrundlage und kein Nachweis, dass bereits alle
administrativen, Migrations-, Import- und Wiederherstellungspfade erfasst sind.

### Nachbewertung, bestätigte Quellen und Schulbuddy

Eine ausdrückliche Nachbewertung und ein Replay nehmen ebenfalls Unit→Child
und validieren die aktiven Zugriffsrechte erneut. Für den späteren User-FK des
Nachbewertungsbelegs und mögliche User-/Session-FKs von Quellbestätigung,
Vokabelimport und Auto-Intent wird der bereits bestehende nicht wartende
User→Session-Schutz vor der Speicherung verwendet. Eine belegte gesperrte
Benutzerzeile führt kontrolliert zu 409; ein globaler Deadlocknachweis ist
das nicht.

Eine zeitgleich veröffentlichte Lernrunde kann bei der ersten Unit-Abfrage
einer Quellbestätigung noch unsichtbar sein. Nach der Child-Sperre prüft die
Bestätigung die verknüpfte Unit-Menge erneut und bricht bei Zuwachs mit 409
ab, bevor sie die Quelle ändert. Bei ausdrücklicher Wiederholung wird die
erweiterte Menge sortiert gesperrt. Tests prüfen beide Reihenfolgen der
Nachbewertung und Quellbestätigung, den Phantomfall samt Wiederholung, den
Widerruf von Sitzung, Familie oder Rolle während Unit-Wartezeit sowie den
bestehenden Schutz der Einzel- und Mehrfachlöschung bei einer neuen Runde.
Bei einer zuerst gespeicherten Quellrevision wird das künstliche alte
Anbieterergebnis verworfen und der simulierte Kostenbeleg vollständig erhalten.
Zwei zusätzliche PostgreSQL-Barrieren lassen Schulbuddy- und automatische
Etappenreservierung in beiden Reihenfolgen um dieselbe Kindersperre konkurrieren;
jeweils wird nur ein Auftrag reserviert. Diese Reservierungstests führen
keinen Anbieteraufruf oder erfolgreiche Tutorhilfe aus. Andere Evidenz-,
Löschungs- und Anbieterpfade und der atomare Versionszähler bleiben offen.

### Aufbewahrung alter Heftseiten

Der Heftseiten-Teil der Aufbewahrung sperrt Runden geordnet vor dem Kind und
ermittelt danach erneut die verknüpften Runden. Ist zwischen beiden Schritten
eine weitere Verknüpfung entstanden, wartet die Bereinigung dieses Kindes auf
den nächsten regulären Durchlauf; sie greift weder in eine ungesperrte Runde
ein noch ergänzt sie eine Sperre in umgekehrter Reihenfolge. Ein künstlicher
PostgreSQL-Test belegt, dass die erste Bereinigung Seite, neue Runde, Antwort
und Journal unverändert lässt. Der zweite Durchlauf prüft die nun vollständig
bekannte Auswahl, entfernt sie gemäß der unveränderten Aufbewahrungsregel und
meldet die Löschung im Journal. Eine aktuelle, nicht betroffene Seite bleibt.
Die 365-Tage-Bereinigung von Lernrunden und Aktivitäten läuft nach den
Heftseitenkaskaden pro Kind in einer eigenen Transaktion. Sie sperrt die
Runden geordnet vor dem Kind, prüft die Rundenauswahl erneut und verschiebt
bei belegter Sperre nur dieses Kind. Gelöschte Runden bleiben in derselben
Transaktion für den Wiederherstellungsabgleich journalisiert. Zwei künstliche
PostgreSQL-Fälle halten einmal das Kind und einmal eine Runde gesperrt:
die alten Daten dieses Kindes bleiben bis zum nächsten Durchgang erhalten,
während fremde abgelaufene Datensätze entfernt und frische Aktivitäten nicht
angetastet werden. Das erweitert das Löschjournal nicht um einzelne
Aktivitäten. Weitere Löschpfade und die lückenlose Evidenzversion bleiben offen.

### Reguläre Antworten und Hilfen bei Veröffentlichung serialisieren

Die drei regulären Kinderaktionen Antwort, Hinweis und Erklärung halten nach
der Unit-Sperre die Child-Sperre bis zum Commit; nach dem Warten werden die
Sitzung und der eigene Kinderzugang nochmals geprüft. Auch idempotente Antwort-
und Hinweis-Replays prüfen nach dem Warten Unit→Child→Session, bevor gespeicherte
Ergebnisse zurückgegeben werden; sie erzeugen keine zusätzlichen Belege. Bei
der Erklärung wird die transaktional sperrende Unit-Abfrage erst nach dem
unabhängig commitenden Rate-Limit ausgeführt.

18 synthetische PostgreSQL-Fälle zeigen die zwei Commit-Reihenfolgen für alle
drei Aktionen, wartenden Sitzungsentzug, geänderte Rolle, abgelaufenen Zugang
und Replays nach Unit-Wartezeit mit intaktem beziehungsweise entzogenem Zugang.
Bei einer bereits gesperrten Sitzung bricht eine Antwort ohne Warteschleife
ab; dies belegt nicht die Abwesenheit aller möglichen Deadlocks. Eine nach
der Veröffentlichung gespeicherte Änderung bleibt erkennbar und löst beim
Öffnen der vorbereiteten Runde einen vorsichtigen Hinweis aus. Diese Tests
belegen keine vollständige Atomarität: insbesondere Quellen- und Unit-Löschung,
Aufbewahrung, Kompetenzzuordnungen, sonstige Aktivitäten und Noten benötigen
eine gesonderte Sperr- und Semantikprüfung. Auch ein fachbezogener
Evidenzversionszähler ist weiterhin nicht vorhanden.

### Erklärungen und Beispiele aus dem geführten Lernablauf

„Erklären“ und „Beispiel zeigen“ konnten dieselbe gespeicherte Hilfsaktivität
wie der direkte Erklärungs-Endpunkt erzeugen. Diese beiden Aktionen nehmen
jetzt ebenfalls Unit→Child und prüfen Sitzung, Rolle und Kinderzugang neu,
bevor sie einen Schritt speichern oder wiedergeben. Ist die Hilfe zuerst
gespeichert, wird ein auf altem Lernstand beruhendes Anbieterergebnis nicht
übernommen. Ist die Vorbereitung zuerst gespeichert, erhält das Kind beim
späteren Start den Hinweis auf den veränderten Lernstand. Beide Reihenfolgen
und ein Widerruf während der Wartezeit werden in PostgreSQL geprüft. Ein
Replay erzeugt keine zusätzliche Hilfe und keine Antwort. Auch „noch einmal
probieren“ kann nach einer anderen Erklärung Unterstützung erfassen. Dieser
Aufruf und sein Replay warten daher ebenfalls auf die Kindersperre und
prüfen die Anmeldung neu. In zwei künstlichen PostgreSQL-Fällen beließ ein
Sitzungswiderruf Fragen, Antworten, Hilfebelege und den gespeicherten
Schritt unverändert. Auch die übrigen Auswahlen am selben Aktions-Endpunkt
prüfen den Kinderzugang nach Unit → Child erneut. Die zusätzlichen
PostgreSQL-Fälle decken Pause und das Anzeigen passender Lerntipps ab; eine
widerrufene Sitzung speichert weder Aktionsmarker noch Pause. Andere
Endpunkte und die vollständige Evidenzversion bleiben separat zu prüfen.

## Lernreise direkt vor dem Anbieteraufruf erneut prüfen

Bei einer manuell angeforderten oder automatisch vorbereiteten Etappe
kann sich der Zugang ändern, während der Worker den bestätigten Stoff
und die bisherigen Fragen zusammenstellt. Die erste Prüfung in
`study_path.process` bleibt bestehen. Vor dem Aufruf liest der Worker
den laufenden Auftrag in einer neuen Datenbanktransaktion und vergleicht
ihn mit dem anfangs geladenen Auftrag. Er prüft die ursprüngliche
Sitzung, die Familienberechtigung, Quellen, Lernplanung, Tarif,
Reservierung, Modellroute, Notfallstopp und Datenschutzfreigabe erneut.
Die Transaktion endet vor dem externen Aufruf. Die Prüfungen vor dem
Speichern der neuen Runde bleiben bestehen.

Die [Prüfung der Lernreise](../backend/tests/test_study_authority.py)
speichert während der Vorbereitung jeweils eine Änderung in einer zweiten
Transaktion. Sie umfasst Abmeldung, abgelaufenen Familienzugang,
Quellenkorrektur, weggefallenen Tarif, geänderte Anbieterrevision,
Notfallstopp und entzogene Datenschutzfreigabe. Der Test verlangt für
beide Arten der Vorbereitung null Aufrufe, keine neue Runde und genau
eine Abrechnung als `failed_not_sent` mit null Kosten.

Hat die [Auftragsüberwachung](../backend/tests/test_auto_stage_worker_interruption.py)
den laufenden Auftrag inzwischen wegen Zeitüberschreitung beendet, bleibt
die vorherige Buchung `failed_unknown` mit voller Reserve erhalten.
Die wiederholte Verarbeitung darf weder erneut abrechnen noch einen
Versand auslösen. Bestehende Antworten bleiben gespeichert.

Die Prüfung erkennt bereits gespeicherte Änderungen. Zwischen der letzten
Datenbankabfrage und dem Transport bleibt ein Zeitfenster. Eine erst
während des Aufrufs entzogene Berechtigung kann die Übermittlung nicht
rückgängig machen. Die tatsächliche Nutzung bleibt abrechenbar.

### Neue Antwort oder Hilfe vor dem Versand am 21.12.2026

Bei `82bd8b3e` konnte eine zweite Anfrage nach dem Zusammenstellen
der Aufgaben eine Antwort speichern, einen Hinweis abrufen oder eine
Erklärung öffnen. Der Worker prüfte vor dem Versand zwar den Zugang
erneut, hatte den Lernstand aber schon in der früheren Transaktion
verglichen. In allen drei Fällen erreichte die Anfrage den simulierten
Anbieter. Erst vor dem Speichern fiel die Änderung auf.

Bei automatischen Folgeetappen mit Anbieteraufruf vergleicht der
[Worker](../backend/schulpilot/study_path.py) den Lernstand jetzt am
Anfang der letzten Transaktion vor dem Versand. Die Zahl der Vergleiche
bleibt gleich. Da das Lesen einer langen Historie dauern kann, prüft
der Worker danach weiterhin den Auftrag, die Anmeldung, die
Quellen, die Planung, die Anbieterfreigabe und die Reservierung.
Rein lokal erzeugte Etappen behalten ihren Vergleich beim Zusammenstellen.
Die Prüfung beim Speichern bleibt für beide Wege erhalten.

Die [drei Regressionstests](../backend/tests/test_automatic_evidence_guard.py)
verwenden die regulären Kinderendpunkte. Die zweite Transaktion beendet
ihre Änderung vor der letzten Versandprüfung. Danach bleibt die alte
Runde mit der Antwort und gegebenenfalls der zusätzlichen Hilfe erhalten.
Der neue Auftrag endet einmal mit `failed_not_sent` und Kosten von null.
Auch zwei weitere Prüfungen der Warteschlange erzeugen keinen Ersatzauftrag.

Das Zeitfenster zwischen der letzten Beobachtung und dem Versand bleibt
offen. Entsteht eine Antwort erst während des Aufrufs, wird das veraltete
Ergebnis weiterhin verworfen und die bereits entstandene Nutzung gebucht.
Der Vergleich garantiert keine atomare Aktualität über alle Schreibwege.

## Für einen belastbaren Versionszähler noch abzudecken

Die zwei Beobachtungen vor dem Anbieteraufruf umfassen nun auch die
Payload-Erstellung. Wird dort bereits eine Änderung erkannt, wird der Auftrag
vor Versand beendet und die nicht genutzte Reservierung freigegeben. Die
Best-Effort-Grenze nach dem Vergleich bleibt unverändert bestehen.

Direkt vor dem Aufruf wird zusätzlich die gespeicherte Elternplanung erneut
verglichen. Der Abgleich umfasst unter anderem die Revisionen der Noten und
die zugehörige Planungseinstellung, ohne sie an den Anbieter zu übermitteln.
Eine in der Aufbauphase erkannte Notenänderung verhindert den Versand.
Kommt dieselbe Änderung erst während des Aufrufs, verhindert der bereits
bestehende spätere Vergleich nur das Speichern der neuen Runde; tatsächlich
angefallene Kosten bleiben verbucht. Eine alte Antwort bleibt in beiden
Fällen erhalten. Der Vergleich ersetzt keine atomare Versionsbindung.

Ergänzung für reguläre Notenänderungen: Die vier Routen für Anlegen,
Bearbeiten, Noteneinstellungen und Lernziel verwenden vor ihrer Änderung
die vorhandene Kindersperre, die auch der Stage-Worker vor dem Speichern
nimmt. Der Elternzugang wird nach dem Warten erneut geprüft. Bei
zuerst gespeicherter Notenänderung verwirft der Worker das bereits
generierte Ergebnis anhand des vorhandenen Planungsabgleichs. In der
umgekehrten Reihenfolge darf die passende Etappe zuerst gespeichert
werden; die anschließende Notenänderung startet oder überschreibt sie
nicht. Vier isolierte PostgreSQL-Fälle prüfen einen Sitzungswiderruf
während des Wartens; zwei weitere benutzen die echte Noten-API und
einen simulierten Anbieter, um beide Reihenfolgen zu prüfen. Alte
Antworten bleiben unverändert. Dies gilt für die genannten Routen
und ersetzt keinen gemeinsamen Evidenzzähler.

Vier weitere isolierte PostgreSQL-Fälle prüfen die reguläre Aufbewahrung
gegen den tatsächlichen automatischen Veröffentlichungsweg: abgelaufene
beantwortete Runde oder einzelner Hinweis, jeweils in beiden Reihenfolgen.
Bei zuerst gesperrter Veröffentlichung verschiebt der Bereinigungslauf die
Löschung; nach dem nächsten Lauf weist die noch unbegonnene Etappe auf eine
mögliche Änderung der Lernbasis hin. Bei zuerst wirksamer Löschung wird das
neue Anbieterergebnis nicht veröffentlicht; die simulierte Kostenbuchung
bleibt erhalten. Beim Löschen der alten Runde entsteht ein Journalauftrag.
Das belegt weder die Wiederherstellung aus dem Journal noch einen Zähler
für alle Schreibpfade.

Die Implementierung eines atomaren Zählers benötigt einen zusammenhängenden
Umbau statt einzelner nachträglicher Updates:

1. **Schreibpfade inventarisieren und auf eine gemeinsame Konvention bringen.**
   Antwort und Hinweis werden in `learning.py` gespeichert, Neubewertungen in
   `assessments.recheck`; Schulbuddy hält Hilfen über `schulbuddy.record_help`
   fest. Die Kriterien von `learning_guidance.strategies` beruhen auf
   `learning_progress.read_ledger` und zusätzlichen Notenprioritäten, nicht
   nur auf dem Marker. Die Unit-Zuordnung in `learning_entry.py`, Änderungen
   von Materialrevisionen/-bestätigung, Quellen- und Unit-Löschungen sowie die
   Aktivitätsbereinigung im Worker müssen ebenfalls berücksichtigt werden.
   Auch ein Fachwechsel müsste das alte und das neue Fach erfassen. Für
   Noten und Quellen bleiben die bestehenden gesonderten Revisionsprüfungen
   notwendig. Bei vielen Quellen/Fächern beteiligte Schlüssel sortieren.
2. **Zähler atomar und privat speichern.** Eine Tabelle mit eindeutiger
   Kombination aus Kind und stabil normalisiertem Fach, Version und Schema-Epoche
   braucht eine Migration für SQLite und PostgreSQL, Lösch-/Exportkonzept und
   einen sicheren einmaligen Rücksetzpunkt für Backups und alte Jobs. Sie darf
   keine Texte enthalten oder als Beherrschungsurteil dienen. Jede relevante
   Änderung und der Zähleranstieg müssen in derselben Transaktion erfolgen;
   Rollbacks und doppelte Idempotenzanfragen dürfen nichts doppelt buchen.
3. **Sperrreihenfolge vorab beweisen.** Bestehende Antworten sperren die Unit,
   andere Pfade zusätzlich das Kind; Quellenlöschung sperrt mehrere Units in
   fester Reihenfolge vor dem Kind. Ein Zähler darf nicht in einem Pfad vor,
   im anderen nach dem Kind gesperrt werden. Vor der Implementierung ist die
   Reihenfolge aller Schreib-, Bereinigungs-, Lösch- und Restorepfade zu
   vereinheitlichen. Datenbanktrigger allein beweisen diese Ordnung nicht und
   können bestehende Child→Zähler-/Zähler→Child-Zyklen erzeugen. Keine Sperre
   darf während des externen Anbieteraufrufs gehalten werden.
4. **Veröffentlichung atomar absichern.** Einen transaktional konsistenten
   Ausgangswert mit dem tatsächlich zusammengestellten Payload verknüpfen;
   nach dem Anbieteraufruf die Rechte, Quellen, Planung und Anbietereinstellung
   erneut prüfen und unter der festgelegten Sperrordnung die unveränderte
   Fachversion bis zum Commit der neuen Unit absichern. Änderungen verwerfen
   nur die neue Generierung, erhalten Kostenbeleg und alle Antworten und
   starten keinen stillen Folgeauftrag. Alte Jobs ohne Versionsbeleg bleiben
   ausdrücklich unbekannt; sie werden nicht rückwirkend als aktuell erklärt.
5. **Mehrgeräte und Betrieb nachweisen.** Auf PostgreSQL parallele Antworten,
   Hinweise, Nachprüfungen, Löschungen und Fachwechsel mit Barrieren vor und
   nach dem Vergleich testen; dieselbe Transaktion zurückrollen, tote Sperren
   und Sperrdauer messen, Fehlversuche/Abrechnung prüfen. Migration,
   Wiederherstellung, Familienisolierung, Legacy-Aufträge, Idempotenz und
   SQLite-Entwicklungstests ergänzen. Erst danach darf ein Start-Hinweis die
   Version als verlässlich verwenden; begonnene/beantwortete Units bleiben
   unverändert.

### Erweiterte Beobachtung von Hilfeereignissen

Neue private Marker der Version 2 beziehen auch ID, Einheit und Zeitpunkt von
`explanation`-Aktivitäten bereits beantworteter Einheiten ein. Dazu gehören
Schulbuddy-Hilfen; nicht ausgewählte Einheiten und andere Kinder oder Fächer
werden weiterhin ausgeschlossen. Der Marker liest weder Aktivitätsdetails
noch Hilfetexte und ist kein Leistungsnachweis. Bei einer festgestellten
Änderung während der KI-Erzeugung wird das Ergebnis wie bisher verworfen und
der tatsächliche Kostenbeleg erhalten. Eine zusätzliche Anfrage erfolgt nicht.

Bereits gespeicherte Marker der Version 1 werden beim Wiederöffnen weiterhin
mit der unveränderten Version-1-Regel verglichen. Dadurch entsteht allein
durch das Upgrade kein falscher Änderungshinweis; solche Marker beobachten
Erklärungen weiterhin nicht. Nicht unterstützte Marker bleiben unbekannt.
Diese Ergänzung schließt weder die Lücke zwischen Vergleich und Commit noch
erfasst sie alle möglichen Evidenz- und Planungsänderungen. Sie ist keine
atomare Aktualitätsgarantie und ersetzt keinen Versionszähler.

## Vorsichtiger Hinweis vor einer Runde

### Kinderansicht auf zwei Geräten am 21.12.2026

Der [Browsertest](../qa/notebook_local_browser.mjs) öffnet zwei automatisch
vorbereitete Etappen mit jeweils fünf Aufgaben im selben Fach. Beide
entstehen mit simulierten Anbieterantworten. Beim ersten Öffnen gibt es
keinen Hinweis. Das Kind startet bei 390 × 900 Pixeln die erste Runde,
beantwortet eine Frage und lädt die Seite erneut. Beim Öffnen der zweiten
Runde erscheint der Hinweis auf einen möglicherweise geänderten Lernstand.
Auch nach einer neuen Anmeldung bei 1280 × 900 Pixeln passt er in den
sichtbaren Bereich. Die zweite Runde bleibt ungestartet. Der erste
Antwortversuch und die ältere Übung mit 87 Sekunden bleiben erhalten.
Der [Datenbankvergleich](../backend/tests/test_notebook_local_browser.py)
umfasst Aufträge, Reservierungen und Verbrauchszähler.

Eine zusätzliche Geräteprobe mit demselben künstlichen Aufbau ließ die
zweite Runde schon **vor** der Webantwort auf einem Android-Emulator
geöffnet. Auf dem Stand `cf698abd` erschien der kurze Hinweis beim
anschließenden Start über den Schaltflächen „Erst selbst probieren“ und
„Hilfe“. Beide waren zeitweise verdeckt. Das war auch im
[Widgettest](../app/test/prepared_round_notice_test.dart) bei 390 × 844
Pixeln mit einfacher und 1,8-facher Schriftgröße reproduzierbar.

Der [Aufgabenraum](../app/lib/unit_screen.dart) zeigt eine erstmals beim
Start erkannte Änderung jetzt im scrollbaren Inhalt. Der Hinweis bleibt
über die bisherige Einblenddauer hinaus lesbar. Die nächste Aktion oder
das Neuladen räumt ihn weg. Ein bereits vor dem Start angezeigter Hinweis
erscheint beim Start kein zweites Mal. Die Aussage bleibt vorsichtig.

Beim erneuten Versuch blieb „Weltraum 2“ nach dem Öffnen auf Android
ungestartet. Chrome speicherte in „Weltraum 1“ eine Antwort und öffnete
die zweite Runde in beiden Breiten. Erst der Tipp auf „Einheit starten“
in der weiterhin offenen Android-Ansicht löste dort einen Start aus.
Im Bildschirmbild waren der Hinweis oberhalb des Einstiegs, die Hauptaktion
und „Hilfe“ gleichzeitig sichtbar. Das Hilfemenü ließ sich öffnen und über
„Zurück zur Aufgabe“ schließen. Der gespeicherte Versuch der ersten Runde
blieb unverändert. Die zweite Runde enthielt keine Antwort. Es blieb bei
zwei simulierten Anfragen, zwei abgeschlossenen Aufträgen und ihren
ursprünglichen Verbrauchsbelegen.

Die lokale Geräteprobe lief mit der separaten Debug-App
`de.dorfspy.schulpilot.updateprobe`, SQLite, Caddy 2.6.2 über lokales HTTPS
und ADB-Portweiterleitung. Das virtuelle Pixel 6 verwendete Android 15,
API 35, Google APIs x86_64 Revision 9 und 1080 × 2400 Pixel bei 420 dpi.
Emulator 37.2.13.0 und Image-Revision 9 weichen von den Projektvorgaben
37.2.12 und 7 ab. Ein Emulatorstart stürzte vor der Installation ab.
Der erfolgreiche Durchlauf verwendete ein neues virtuelles Gerät.
Diese Beobachtung gilt weder als Hardwareabnahme noch als Nachweis
eines echten Anbieteraufrufs.

### Bedeutung und Grenzen des Hinweises

Nur im Kinderzugang einer noch nicht begonnenen, unbeantworteten automatischen
Etappe mit eindeutig zuordenbarem abgeschlossenem Auftrag zeigt ein erkannter
Markerunterschied einen vorsichtigen Hinweis. Er blockiert den Start nicht;
der private Marker wird nicht ausgegeben. Ein fehlender, alter oder
mehrdeutiger Marker bedeutet unbekannt, nicht „aktuell“. Der Job kann nach
Ablauf der Aufbewahrung fehlen. Die Anzeige ist deshalb keine Garantie für
Aktualität und beantwortete oder bereits begonnene Runden bleiben unverändert.

Beim ausdrücklichen Start prüft der Server Sitzung und Kinderzugang nach
der Rundensperre erneut, auch wenn der Aufruf eine bereits aktive oder
abgeschlossene Runde wieder öffnen würde. Ist die Sitzung in der Wartezeit
widerrufen worden oder der Zugang abgelaufen, werden weder Rundeninhalte
ausgeliefert noch Startaktivität oder Lernzeit erzeugt. Die Prüfung umfasst
auch eine pausierte Runde. Beim Pausieren, beim Bestätigen der Einführung
und bei der laufenden Lernzeiterfassung wird derselbe Zugang nach dem Warten
erneut geprüft. Die gemeinsame Sperre für gültige Lernzeitmeldungen mehrerer
Geräte bleibt bestehen. Das ist keine Abnahme aller Schreibaktionen.

Beim ausdrücklichen Start wird der private Marker für eine noch nicht
begonnene Runde direkt vor deren Aktivierung erneut beobachtet. Wenn erst nach
dem Öffnen der Rundenansicht eine Änderung erkennbar wurde, meldet die App sie
im Aufgabenraum und lässt das Kind fortfahren. Der Start löst keine neue KI-Erzeugung aus.
Eine PostgreSQL-Prüfung lässt zwischen Ansicht und Startbeobachtung eine andere
Transaktion eine Antwort speichern. Dies belegt diesen konkreten Fall, keine
Atomarität: Eine spätere Änderung nach der Beobachtung kann weiterhin
unbemerkt bleiben; eine verlorene Startantwort übermittelt den Hinweis nicht
nachträglich an ein anderes Gerät. Nicht interpretierbare historische
Marker-Payloads und ausdrücklich erkannte ungültige Evidenzmetadaten ergeben
für diesen Hinweis „unbekannt“ und blockieren die Runde nicht. Datenbank-,
Berechtigungs- und unerwartete Programmfehler werden nicht verschluckt.
Ein zuvor isoliert auf PostgreSQL reproduzierter `DataError` durch ungültige
historische `attempt_number`-Metadaten wird in den geprüften Lernstands- und
Sortierpfaden jetzt durch typ- und wertegeprüfte Ausdrücke vermieden;
beschädigte Belege werden konservativ eingeordnet und nicht verändert. Die
reguläre Startprojektion wird vor dem Commit erstellt, sodass ihr Scheitern
den Start zurückrollt. Dies sichert keine spätere HTTP-Serialisierung oder
Netzwerkzustellung ab. In der Rundenansicht und der älteren ausführlichen
Übersicht werden nicht endliche Zeitstempel einer gespeicherten Antwort
oder Nachbewertung nun als unbekannt ausgegeben, statt den ganzen Abruf
scheitern zu lassen. Gültige Zeitpunkte und die gespeicherten Antworten
und Bewertungen bleiben unverändert. Geprüft für Kinder und Eltern;
andere Zeitvergleiche und der vollständige Evidenzversionszähler bleiben
offen.

Eine ausdrückliche Neuvorbereitung derselben bereits gespeicherten Etappe ist
noch nicht verfügbar. Der bestehende Generator lehnt eine belegte `unit_id`
ab. Eine neue Version benötigt einen eigenen idempotenten POST, Unit→Child-
Sperrung, unveränderte alte Unit samt Antworten, eine eindeutige und bei
Parallelstarts geprüfte Lernwegverknüpfung, erneute Quellen-/Familien-/Tarif-
und Anbieterprüfung sowie getrennte Kostenreservierung. Das Öffnen der Runde
oder der Hinweis dürfen keine KI starten. Erst nach diesen Prüfungen und
Mehrgeräte-/Fehler-/Erhaltstests darf eine solche Aktion angeboten werden.

## Automatische Gegenprüfung einer bereits verknüpften Quelle

Die zweite Fotoerkennung läuft weiterhin als einzelner regulär reservierter
Anbieterauftrag; während des externen Aufrufs werden keine Einheiten- oder
Kindersperren gehalten. Für die anschließende Veröffentlichung sperrt der
Worker vorhandene verknüpfte Einheiten in stabiler ID-Reihenfolge vor dem Kind.
Danach prüft er Sitzung, Familie, Quelle und Anbieter erneut und kontrolliert,
ob zwischenzeitlich eine weitere Einheit verknüpft wurde. Bei einer neuen
Verknüpfung wird die Gegenprüfung nicht veröffentlicht. Eine erfolgreiche
Quellrevision markiert bestehende abhängige Einheiten als quellenveraltet;
ihre Aufgaben und Antworten bleiben erhalten.

Benutzer- und Sitzungssperren werden nur kurz und ohne Warten angefordert.
Beim Fehlerpfad begrenzt ein Savepoint diese Sperrprüfung: Ein gesperrter oder
nicht mehr berechtigter Absender verhindert den Quellprüfbeleg, aber nicht die
normale Verbuchung eines bereits berechneten Anbieterfehlers. Es gibt keinen
automatischen Folgeaufruf. Eine während des externen Aufrufs entzogene
Berechtigung wird vor der Veröffentlichung erneut geprüft; die Prüfung macht
den externen Aufruf selbst nicht rückwirkend ungeschehen.

Sechs isolierte PostgreSQL-Parallelitätstests mit künstlichem Material und
simulierten Anbieterantworten prüfen Einheitensperre, neu verknüpfte Einheit,
Sitzungswiderruf vor und nach der abschließenden Prüfung sowie Abrechnung bei
gesperrtem Benutzer und gesperrter Sitzung. Sie belegen diese konkreten
Interleavings, keinen echten Anbieteraufruf und keine globale Freiheit von
Deadlocks oder vollständige Atomarität aller Evidenz- und Veröffentlichungspfade.

### Erste Fotoerkennung

Auch die erste Erkennung sperrt vorhandene verknüpfte Einheiten vor dem Kind
und prüft nach der Kindersperre auf neu hinzugekommene Verknüpfungen. Sind
Lernrunden betroffen, wird die Abschrift nicht überschrieben; Antworten und
normaler Kostenbeleg bleiben erhalten. Bei Aufträgen mit gebundener Sitzung
werden Benutzer und Sitzung vor der abschließenden Rechteprüfung kurz ohne
Warten gesperrt. Das gilt auch für Tagesvorbereitung und erneutes Einlesen;
ältere Einzelaufträge ohne gespeicherte Sitzungsbindung erhalten keinen
nachträglich erfundenen Absender. Das gespeicherte Bild wird nach dem Aufruf
nochmals mit den tatsächlich versendeten Bytes verglichen.

PostgreSQL-Tests verwenden künstliche Bilder und simulierte Anbieterantworten.
Der Bytevergleich schützt nicht vor einer nach dem Vergleich unabhängig von
der Datenbank erfolgenden Änderung der Datei. Historische Aufträge ohne
Sitzungsbindung erhalten keinen nachträglich erfundenen Absender.

### Anbieter- und Datenschutzfreigabe beim Fotoabgleich

Bei der OCR-Reservierung hält die Transaktion die Anbieterzeile wie bisher;
die Installationsfreigabe wird vor dem Commit zusätzlich ohne Warten gesperrt
und die Berechtigung frisch geprüft. Bei der automatischen Gegenprüfung wird
zudem die genaue Fassung der Prüfeinstellung nach der Reservierung nochmals
kontrolliert. Eine gleichzeitig geänderte Einstellung rollt den noch nicht
bezahlten Auftrag samt Reservierung zurück.

Nach der Antwort wird die Anbieterzeile vor der Kostenverbuchung kurz ohne
Warten gesperrt. Erst nach den Ledgerbuchungen folgt die Installationszeile
ebenfalls ohne Warten. Route und Datenschutzfreigabe werden frisch geprüft.
Ist eine Betreiberänderung schon aktiv, wird die Veröffentlichung verworfen;
der separate Fehlerabschluss verbucht den bekannten Anbieterpreis. Erlangt
die OCR zuerst die Sperren, wartet die Änderung bis zum Commit. Das gilt für
den ersten und den zweiten Erkennungsauftrag. Es gibt keinen automatischen
Providerretry. Die Sperren bestehen nicht während des Netzwerkaufrufs: Ein
Entzug nach der letzten Vorprüfung und vor oder während der Übertragung kann
einen bereits ausgelösten Aufruf nicht rückwirkend verhindern.

Zehn PostgreSQL-Interleavingtests verwenden ausschließlich künstliche Fotos
und simulierte Anbieterantworten. Sie prüfen diese konkreten Reservierungs-
und Commitreihenfolgen samt Kostenbelegen; andere Provider- und
Veröffentlichungspfade sowie echte Netzanfragen sind dadurch nicht abgenommen.

### Automatische Vorbereitung einer Einzelheft-Runde

Die Reservierung bindet den gespeicherten Benutzer und die Sitzung unter der
Kindersperre an einen kurzen PostgreSQL-Transaktionsabschluss. Sind Benutzer
oder Sitzung durch eine andere Kontoaktion gesperrt, wird der noch unbezahlte
Intent unverändert zurückgestellt; ein späterer Schedulerlauf prüft ihn neu.
Dabei entstehen kein Auftrag, keine Reservierung und kein Anbieteraufruf.
Ein tatsächlicher Widerruf oder veränderte Familienrechte sperren den Intent
wie bisher. Vor der Veröffentlichung werden zusätzlich Benutzer und Sitzung
serialisiert und mit den gespeicherten Intent-IDs verglichen. Die Sperren
werden während der KI-Anfrage nicht gehalten. Ein Widerruf während der
Anfrage wird danach erneut geprüft, die bereits angefallenen Kosten bleiben
nachvollziehbar. Bereits gespeicherte Antworten werden nicht verändert.

PostgreSQL-Barriereprüfungen decken Benutzer- und Sitzungssperre während der
Reservierung, das unbezahlte Zurückstellen bei belegtem Konto, eine
Quellrevision vor der Kindersperre sowie die Deaktivierung während des
Veröffentlichungscommits ab. Diese künstlichen Prüfungen belegen keinen
echten Anbieteraufruf und keine Vollständigkeit aller Autorisierungs- oder
Quelländerungspfade. Der zusätzliche Intent-Absendervergleich greift nur bei
eindeutig anhand der gespeicherten Material-, Revisions- und Jobverknüpfung
zuordenbaren automatischen Aufträgen; fehlende oder beschädigte Verknüpfungen
sind damit nicht pauschal repariert.

Neue automatische Einzelheft-Aufträge erhalten zusätzlich eine private,
serverseitig gesetzte Intent-Kennung. Vor dem Anbieteraufruf und vor der
Veröffentlichung müssen Intent, Kind, Quellrevision, Job, Status und Absender
zusammenpassen. Der Worker weist auch alte automatische Aufträge mit der
exakten internen `notebook-auto`-Idempotenzkennung zurück, falls die
Verknüpfung fehlt. Ein manuell gewählter Schlüssel in diesem internen
Namensraum unterliegt vorsichtshalber derselben Prüfung. Die Kennung gelangt
weder in die Job-API noch in den Anbieterprompt. Bei Verlust während eines
Aufrufs bleibt dessen regulärer Kostenbeleg erhalten; es wird keine Runde
veröffentlicht oder automatisch erneut erzeugt. Synthetische Tests decken
die Fälle vor und während des Aufrufs sowie intakte alte und manuelle
Aufträge ab. Wenn bei einem Altauftrag sowohl Intent als auch interne
Idempotenzkennung fehlen, kann seine Herkunft weiterhin nicht sicher
rekonstruiert werden; diese Fälle sind nicht pauschal als geschützt belegt.
In isolierten künstlichen Tests bestanden 108 SQLite-Fälle (zwei PostgreSQL-
Sperrtests dort übersprungen), zehn gezielte PostgreSQL-Fälle und sieben
vorhandene PostgreSQL-Sperr-/Widerrufstests. Dabei wurde kein echter Anbieter
aufgerufen; die Verlustfälle verwendeten eine simulierte Kostenbuchung.

Ergänzend wird bei erkannten automatischen Aufträgen auch die interne
Idempotenzkennung vor und nach dem Anbieteraufruf mit Benutzer, Quellseite
und Revision des gespeicherten Intents verglichen. Bei künstlich verändertem
Schlüssel wird keine Runde veröffentlicht; bei einer Änderung während des
simulierten Aufrufs bleibt die simulierte Kostenbuchung erhalten. Der Intent
wird blockiert und nicht automatisch wiederholt. Intakte alte Aufträge und
manuelle Aufträge außerhalb des internen Namensraums bleiben verwendbar.
Dieser synthetisch reproduzierte Integritätsfall belegt keinen entsprechenden
Vorfall im Betrieb und keine vollständige Absicherung beschädigter Daten.
Zwölf Kombinationen aus falschem Benutzer, falscher Seite und Revision, vor
und während des Aufrufs sowie mit neuer und historischer Kennzeichnung wurden
mit SQLite und PostgreSQL geprüft; ein echter Anbieter wurde nicht aufgerufen.

Auch bei alten Aufträgen ohne Marker bestimmt eine noch vorhandene
Intent-Job-Verknüpfung deren Herkunft: Beschädigte oder leere Kennungen und
ungültige Quellenmetadaten werden vor und nach dem simulierten Anbieteraufruf
abgewiesen. Mehrere Intents für denselben Job sind widersprüchlich und werden
ebenfalls nicht veröffentlicht. Ein nicht-eindeutiger Index auf `job_id`
unterstützt diese Prüfung; Migration 0072 erhält bestehende Datensätze.
Unverknüpfte manuelle Aufträge bleiben unverändert. Fehlen bei alten
Aufträgen sowohl die Verknüpfung als auch die interne Kennung, ist die
Herkunft weiterhin nicht zuverlässig feststellbar.

Auch der alte direkte Auftragslink für Kinder prüft die gespeicherte
Intent-Verknüpfung, wenn beide Kennzeichnungen im Auftrag fehlen. Ein noch
verknüpfter widersprüchlicher Auftrag hält sein Ergebnis zurück, statt sich
als manueller Auftrag auszugeben. Ein echter manueller Auftrag ohne
Verknüpfung und die Elternansicht bleiben unverändert. Die Prüfung
schreibt weder das gespeicherte Ergebnis um noch startet sie etwas neu.

### Automatische Folgeetappen und Abrechnung bei Preisüberschreitung

Der automatische Tagesplan sperrt vor der Reservierung zusätzlich Benutzer
und Sitzung ohne Warten und prüft sie danach erneut. Eine belegte Sperre
verschiebt allein die noch unbezahlte Planung. Vor dem Reservierungscommit
wird die Installationsfreigabe erneut gesperrt und die Anbieterfreigabe frisch
gelesen. Vor der Veröffentlichung werden dieselbe Sitzung und der Benutzer
sowie die Anbieter- und Installationsfreigabe kontrolliert; Änderungen an
Seiten oder Planung bleiben durch die Kindersperre und vorhandene Prüfungen
geschützt. Alte Antworten und bekannte Kosten bleiben erhalten. Es werden
keine Datenbanksperren während der KI-Anfrage gehalten.

Ein PostgreSQL-Renntest zeigte zuvor einen echten Deadlock zwischen einer
parallelen Reservierung (Anbieter vor globalem Kostenbucket) und einem
Preisüberlauf (Kostenbucket vor Anbieter für den Notfallstopp). Die Buchung
sperrt nun bei möglichem Preis- oder Gebührenüberlauf zuerst den Anbieter und
danach die Kostenbuckets; bei unbekanntem Preis bleibt die Reservierung wie
bisher erhalten. Das gilt auch für nachträgliche Generation-/Gebührenabstimmungen
und Operatorabrechnungen, die einen Überlauf feststellen. Synthetische Parallelitätstests
mit zwei Kindern prüfen getrennt Modellpreis- und Gebührenüberläufe, erhaltene
Buchungen und den Notfallstopp. Ein gesperrter Anbieter kann bei einem
tatsächlichen Überlauf den Fehlerabschluss bis zum Ende der Betreiberänderung
verzögern. Diese Tests belegen nicht die Deadlockfreiheit aller Datenbankpfade.

Positive OpenRouter-Schätzungen ohne bestätigten Kostenbeleg gelten weiterhin
als unbekannt und lösen keine Überlaufsperre aus. Getestet sind sowohl der
persistente Auftrag als auch die nichtpersistente Operatorabrechnung bei
gleichzeitig gesperrter Anbieterzeile; Reservierung und unbekannter Beleg
bleiben erhalten. Bestätigte Modell- oder Gebührenüberläufe aktivieren den
Notfallstopp weiterhin.

Ein weiterer isoliert reproduzierter Zyklus betraf eine künstliche
Schulbuddy-Operatorprobe mit bekanntem Kostenbeleg: Deren Bucketbuchung
erfolgte vor der späteren Änderung der Modellbindung, während eine reguläre
Veröffentlichung die Modellbindungen vor dem Bucket sperrt. Die Probe sperrt
nun nach dem externen Katalogtest und vor ihrer Buchung beide Bindungen in
stabiler Reihenfolge und prüft sie erneut. Zwei PostgreSQL-Tests belegen, dass
eine konkurrierende Änderung an Anbieterzeile 1 oder 2 den Operatorbeleg und
einen bestehenden Notfallstopp nicht verliert. Die tatsächlichen Kosten einer
Codex-Kontoanmeldung können weiterhin unbekannt sein.
