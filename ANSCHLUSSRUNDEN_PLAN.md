# Fachvorgaben für gezielte Anschlussrunden: technische Planung

Stand: Prototyp, nicht für Release freigegeben. Bestehende Anschlussrunden behalten zwei gebundene Aufgaben; die Elternoberfläche nennt diese Ausnahme ausdrücklich.

## Nachgewiesene Bindungen

`providers.practice_tasks` legt bisher `q1` und `q2` auf die bestätigten Lernziele fest; `PracticeUnitOutput` und `coaching.save_report` verlangen exakt diese zwei Paare. `controller_jobs.py` validiert ebenfalls das bisherige Schema. `fraction_practice_plan.plan` benötigt zwei unterschiedliche, noch nicht verwendete Quellbrüche und bindet ihre mathematischen Kerne vor dem Anbieteraufruf. `unit_fraction_compositions.validate_practice_history` prüft den Plan nach dem Aufruf erneut. Die Spezialpfade `coach_fraction_expansions`, `review_fraction_plan` und `review_divisibility_plan` binden und prüfen jeweils zwei mathematische Aufgaben samt Darstellung. Eine pauschale Erweiterung der Schemagrenze oder das nachträgliche Zuordnen würde diese Garantien unterlaufen.

## Sicherer Umsetzungspfad

1. V2-Auftragsversion samt unveränderlichem Fachanzahl-Snapshot unter Kindersperre speichern; Wiederholung eines Idempotenzschlüssels behält das Original. Vor und nach dem Aufruf Quellenrevision, Planung und Einstellung prüfen. Alte Aufträge und bestehende Einheiten unverändert lassen.
2. Die ersten beiden ID-/Lernzielpaare unverändert bilden, weitere IDs eindeutig einem belegten Ziel zuordnen. V2-Ausgabeschema bindet exakte Anzahl und sämtliche Paare, inklusive Duplikatprüfung. Keine bloße Umetikettierung.
3. Für jeden tatsächlich zutreffenden Spezialplaner Anzahl, Kandidatenpool, Geschichte, grafische Bindung und Nachprüfung getrennt erweitern. Insbesondere muss der Bruchplan genügend unterschiedliche, unverbrauchte Originalbrüche nachweisen; eine fiktive Ergänzung oder Wiederholung ist unzulässig.
4. Vor Reservierung feststellen, ob der einschlägige Planer die Anzahl wirklich belegen kann. Falls nicht, bestehende Zweier-Anschlussrunde ausdrücklich als Ausnahme anbieten und deren tatsächliche Anzahl anzeigen. Auf keinen Fall funktionierende Zweier-Übungen hinter einer Fachvorgabe blockieren. Ein Anbieterfehler wird nicht durch fingierte Aufgaben ersetzt.
5. Controller- und anderen separaten Erstellungspfad jeweils ausdrücklich integrieren oder als Ausnahme anzeigen. UI und API müssen identische Semantik haben.

## Erforderliche Prüfungen

Künstliche PostgreSQL-Tests mit 2/3/4/5 Aufgaben und einem oder zwei belegten Lernzielen, mehrere Familien, korrekte Schema- und Grafikbindung, Duplikate und falsche Ziele, Kandidatenmangel und vollständiger Tagesverlauf, Änderung von Quellen/Einstellungen während Anbieteraufruf, unberührte Bestandsantworten, Idempotenz und keine Kosten vor einer abgelehnten lokalen Planung. Jeden Spezialplaner mit gültigen und ungültigen Beispielen testen. Die bestehende Zweier-Runde muss bei gesetzter Fachvorgabe weiterhin funktionieren. Anschließend Frontend- und gegebenenfalls reale Anbieterabnahme mit künstlichen Inhalten.

## Versuchsergebnisse

Ein nicht eingecheckter Prototyp mit unveränderter Dublettenprüfung und synthetischem OpenRouter-Transport: Die aus einer Geschichte-Quelle gebundene Grafik stellt drei Antwortoptionen bereit. Drei unterschiedliche Antwortindizes bestehen die Transportprüfung; dies ist kein Qualitätsnachweis für die Aufgaben. Vier verschiedene Indizes scheitern an der Grafik-/Antwortbindung. Werden bei drei Aufgaben bloß zwei Antworten wiederholt, verwirft die bestehende Dublettenprüfung die Runde. Mehr Aufgaben erfordern daher vor dem Aufruf eine hinreichend große Auswahl eigenständig belegter Aufgabenkerne oder mehrere geeignete geprüfte Darstellungen. Die Anzahl darf nicht einfach angehoben werden.
