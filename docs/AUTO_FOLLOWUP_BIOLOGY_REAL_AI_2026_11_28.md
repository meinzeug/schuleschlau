# Künstlicher Echt-KI-Test: Biologie und automatische Folgeetappe

Am 28.11.2026 wurde eine feste, künstlich erzeugte Biologieseite zu Fotosynthese in getrennten lokalen SQLite-Testfamilien über den regulären Upload-, Erkennungs-, Paket- und Workerweg geprüft. Bild-SHA-256: `498c8a83a295782a70e399d41fa21e838be3e1e4ad07d9d1518c5ed2dbcd3fc1`. Es wurden keine echten Kinderdaten verwendet, keine Schülerantworten eingetragen und keine Folgeaufträge per zusätzlichem HTTP-POST gestartet. Jeder Versuch hatte normale lokale Reservierungen; nach einem Fehler erfolgte kein automatischer Retry. Die eigenständige künstliche Testroute nutzte aktuelle öffentliche Endpunktdaten und die eigene ZDR-Abfrage, nicht die kopierte Produktionskonfiguration.

| Eigenständiger Lauf | Ergebnis | Kosten USD |
| --- | --- | ---: |
| Ausgangslauf | OCR und Gegenprüfung fertig; Paket wegen ungültiger Grafikdaten verworfen | 0,052816 |
| Diagnose | Gleiches Fehlerbild beim Paket | 0,058072 |
| Quellenbindung nach erstem Fix | Paket an gebundenem Frageanker verworfen | 0,044244 |
| Wortform-Nachtest | Einstiegspaket mit nachweislich passender Quellgrafik fertig; automatische Folgeetappe an Grafikdaten gescheitert | 0,087580 |
| Folgegrafik-Nachtest | Paket am gebundenen Frageanker verworfen | 0,048816 |
| Separater Integrationstest | Paket am gebundenen Frageanker verworfen | 0,049265 |
| Gesamt | Alle Providerkosten bekannt | **0,340793** |

Die erste inhaltsfreie Diagnose lokalisierte drei Grafikblock-Schemafehler. Eine ausschließlich künstliche temporäre Validierungsdiagnose zeigte danach: Das Modell hatte für die Fotosyntheseseite Streudiagramme mit Zahlenpaaren erzeugt, obwohl die Quelle keine Messwerte enthielt. Die vorhandene Prüfung verwarf diese Werte korrekt; sie wurden weder ersetzt noch veröffentlicht.

Die bereits vorhandene Referenz `biology.photosynthesis.exchange` wurde ursprünglich nicht gewählt, weil der wörtlich belegte Satz zur Umwandlung von Wasser und Kohlenstoffdioxid mit Lichtenergie in Zucker und Sauerstoff nicht zur sehr engen Erkennungsgrammatik passte. Die Grammatik akzeptiert jetzt auch diese vollständige positive Satzfolge. Tests verwerfen fehlende oder verneinte Stoffe und als falsch gekennzeichnete Aussagen. Singular und Plural von „Pflanze“ sind separat als gültige Wortformen geprüft; **sie sind nicht als Ursache der echten Ankerfehler nachgewiesen**.

In einem echten Lauf wurde nach dieser Änderung ein Paket gespeichert. Seine Einleitung verwendete nachweislich die versionierte Fotosynthese-Referenz mit den vier tatsächlich belegten Stoffen und ohne erfundene Zahlen. Die beiden gespeicherten Fragen behandelten Lichtaufnahme beziehungsweise Lichtbedarf. Ihre vorhandenen Auswahlmöglichkeiten und Musterlösungen waren fachlich korrekt; die geprüften Tipps verrieten die jeweilige Lösung nicht. Die folgende automatische Etappe scheiterte an der Grafikvalidierung und wurde nicht gespeichert.

Für eine spätere Verstehen-Folgeetappe kann derselbe quellengebundene Grafikvertrag nun auch dort vorab ausgewählt werden. Er verlangt die vollständige bestätigte Quelle, verwendet keine Grafik in der Abrufphase und verwirft Antworten, die wörtlich im gegebenen Einführungstext stehen. Ein lokaler Schema-/Offenlegungstest belegt diese begrenzte Bindung; eine allgemeine semantische Nichtoffenlegung ist damit nicht bewiesen. Der Transporttest bestätigt, dass der Pflanzen-/Fotosynthese-Anker im an den Anbieter gesendeten Schema erhalten bleibt. Warum die echten Anbieterausgaben wiederholt die anschließende Ankerprüfung verletzten, bleibt ohne verbotene Speicherung von Modellantworten ungeklärt.

**Offen:** Nach der neuen Folgeetappenbindung konnte kein vollständiger echter Biologielernweg abgeschlossen werden, weil die letzten beiden eigenständigen Tests bereits beim Paketankern scheiterten. Es gibt deshalb keinen Echtbeleg für fachliche Qualität, Tipps oder Sichtbarkeit einer erfolgreich gespeicherten biologischen Folgeetappe. Eine sichtbare Browser-, Android- und Pushabnahme fand in diesen Läufen ebenfalls nicht statt. Die flüchtigen künstlichen Datenbanken, Diagnosedateien und die Testroute wurden nach der Prüfung entfernt. Der Opt-in-Test `backend/tests/test_auto_followup_biology_real_ai_optin.py` bleibt standardmäßig deaktiviert und sendet ausschließlich das feste künstliche Bild, wenn er ausdrücklich aktiviert wird.
