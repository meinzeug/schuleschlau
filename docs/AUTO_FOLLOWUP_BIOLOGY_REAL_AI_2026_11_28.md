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

Ein weiterer lokaler Schritt ergänzt `photosynthesis-facts-1`: Wenige ausdrücklich formulierte Fakten wie Wasseraufnahme durch Wurzeln, Lichtaufnahme durch Blattfarbstoff und Zuckernutzung werden nur aus demselben bestätigten Material wie der vollständige Prozessbeleg erkannt. Nur ein vollständiger, unverfälschter und nicht als falsch gekennzeichneter Satz kann als passender Etappenanker gelten. Damit ist der im künstlichen Beispiel tatsächlich gewählte Wasseraufnahme-Anker zulässig; Zellaufbau, Teilsätze und Belege einer anderen Seite bleiben ausgeschlossen. Das ist eine versionierte **Faktenankerprüfung**, noch keine deterministische Aufgabenplanung oder verlässliche Erkennung aller paraphrasierten Altfragen. Die neue Zuordnung wurde lokal getestet und bisher nicht durch einen weiteren echten KI-Auftrag abgenommen.

## Einmaliger Nachtest nach `photosynthesis-facts-1`

Ein weiterer eigenständiger künstlicher Echtlauf nach dem Faktenanker-Baustein bestätigte und prüfte das Foto, scheiterte aber beim Paket; eine Runde oder Folgeetappe wurde nicht gespeichert. Der Lauf stoppte ohne automatischen Retry. Die neue statische, inhaltsfreie Diagnose lautete `prepared_graphic_photosynthesis_anchor`: Der Pflanzenanker war vorhanden, das zum bestätigten Beleg gehörende Wort „Fotosynthese“ fehlte in der betreffenden Frage. Der künstliche Quelltext enthielt das Wort. Das zeigt die konkret verletzte Bedingung, erklärt aber nicht, warum das Modell den gebundenen Anker nicht einhielt.

Die drei regulär verbuchten Aufträge kosteten 0,001166 USD für Luna-OCR, 0,017704 USD für Sol-Gegenprüfung und 0,027800 USD für das abgewiesene Sol-Paket, zusammen **0,046670 USD**; sämtliche Kosten waren `reported`. Mit den sechs vorangegangenen Läufen beträgt der dokumentierte Gesamtverbrauch **0,387463 USD**. Eine fachliche Abnahme neuer Aufgaben, Hinweise oder einer Folgeetappe war in diesem Lauf nicht möglich. Das aktuelle Faktenanker-Modul bleibt ohne erfolgreiche Echtabnahme des vollständigen Biologielernwegs.

## Zwei isolierte Nachtests mit festem künstlichem Foto

Der erste Nachtest verwendete zwei servergeplante, quellgebundene Einstiegsfragen.
Das Einstiegspaket wurde gespeichert, die zusätzliche automatische Etappe aber
bei der Grafikprüfung verworfen. Ihre Prozessreferenz wurde nun tatsächlich
angeboten; der enge Binder blieb inaktiv, weil einer der vom allgemeinen
Etappenplaner ausgewählten wörtlichen Anker einen anderen Zusammenhang
betraf. Die konkrete beanstandete Modellausgabe wurde nicht gespeichert.
Die vier regulär verbuchten Aufrufe kosteten 0,001205 USD, 0,019494 USD,
0,020076 USD und 0,047632 USD, zusammen **0,088407 USD**.

Nach einer gezielten lokalen Korrektur wurde ein eigenständiger neuer Lauf
ausgeführt. Zwei Fotoerkennungen, Einstiegspaket und genau eine automatische
Folgeetappe wurden erfolgreich gespeichert; keine Antwort wurde übermittelt.
Die Einstiegs- und Folgefragen waren jeweils vor dem Anbieteraufruf aus einer
einzelnen passenden Quelle vorgeplant, und die Prozessgrafik war an diese
Quelle gebunden. Die Lösungsgrafiken wurden vor Antworten serverseitig nicht
ausgeliefert. Die vier Kosten betrugen 0,001330 USD, 0,017594 USD,
0,020180 USD und 0,027712 USD, zusammen **0,066816 USD**. Alle Kosten waren
`reported`; für beide Nachtests zusammen **0,155223 USD**, für alle hier
dokumentierten künstlichen Biologietests **0,542686 USD**.

Die vier Fragen, Antworten und Hinweise wurden anhand der künstlichen Quelle
fachlich geprüft: Die Einstiegsfragen behandeln Wasseraufnahme und
Zuckernutzung, die beiden unterschiedlichen Auswahlfragen Lichtaufnahme und
Wasserweg; die richtigen Auswahlpositionen unterscheiden sich. Die Grafik
zeigt Wasser und Kohlenstoffdioxid als Ausgangsstoffe sowie Zucker und
Sauerstoff als Produkte korrekt. **Offen bleibt**, dass diese allgemeine
Prozessgrafik weder den Blattfarbstoff noch den Wasserweg durch den Stängel
unmittelbar zeigt. Deshalb ist die aufgabenspezifische grafische Erklärung
nicht vollständig abgenommen. Der erfolgreiche Lauf war ein lokaler API-/
Worker-Test; Browser, Android und Push wurden dabei nicht getestet.

Die dabei erprobten vorläufigen Planungsänderungen werden nicht als fertiger
Fix übernommen: Die Prozessgrafik ist kein aufgabenspezifischer Nachweis für
die Lichtaufnahme oder den Wassertransport. Dafür fehlen geprüfte, jeweils
quellen- und aufgabengebundene Darstellungen. Der erfolgreiche Lauf belegt
deshalb weder eine ausreichend anschauliche Erklärung noch einen Abschluss
des offenen Roadmap-Punkts. Der Produktivstand wurde nicht verändert.

Ein weiterer isolierter Test mit vier neuen, auf die jeweiligen Aufgaben
gebundenen **schematischen Text-/Pfeildarstellungen** speicherte die
Einstiegsrunde: Wasser → Wurzeln und Zucker → Wachstum/Energie wurden aus
jeweils demselben bestätigten künstlichen Quelltext rekonstruiert und vor der
Antwort serverseitig nicht in die öffentliche Ansicht übernommen. Die Folgeetappe schlug nach dem Modellaufruf fehl;
es erfolgte kein automatischer Wiederholungsversuch. Die datensparsame
Diagnose lautet `visual/schema_validation`; die Modellantwort wurde nicht
gespeichert. Die vier tatsächlichen Kosten betrugen 0,001174, 0,020174,
0,022296 und 0,029172 USD, zusammen **0,072816 USD**, jeweils `reported`.

Ein lokaler Gegenversuch mit demselben Grafikschema zeigte unabhängig davon
einen reproduzierbaren Konflikt: Der allgemeine Zitaterweiterer änderte für
das aus „Blättern“ gebildete Label „Blätter“ einen unveränderlich gebundenen
Szenenbeleg. Der Proof wies die Änderung korrekt zurück. Der Reparaturschritt
wird für die vier dedizierten Proofreferenzen ausgelassen; deren vollständige
Quellen-, Aufgaben-, Referenz- und Aufdeckprüfung erfolgt weiterhin danach.
Ob dieser Konflikt den konkreten Anbieterfehler verursacht hat, ist mangels
gespeicherter Modellantwort unbekannt. Ein isolierter Wiederholungslauf nach
diesem Codefix muss gesondert beurteilt werden.

Der einmalige neue isolierte Lauf nach dem Fix speicherte beide Fotoerkennungen,
die Einstiegsrunde und genau eine automatisch erzeugte Folgeetappe. Die vier
Fragen nutzten jeweils ihre eigene passende Referenz für Wurzeln, Zuckernutzung,
Lichtaufnahme und Wasserweg. Der reguläre serverseitige Sichtbarkeitsfilter
hielt alle vier Lösungsszenen vor der Beantwortung zurück. Es wurden keine
Antworten oder Lernzeiten eingetragen. Die einzelnen gemeldeten Kosten waren
0,001211 USD (Luna-OCR), 0,017894 USD (Sol-Gegenprüfung), 0,021632 USD
(Sol-Einstieg) und 0,029410 USD (Sol-Folgeetappe), zusammen **0,070147 USD**.
Für alle hier dokumentierten künstlichen Biologieläufe ergeben sich
**0,685649 USD**. Alle Kosten des neuen Laufs waren `reported`.

Die Aufgaben und Erklärungen passten zum künstlichen Quelltext. Ein Tipp zur
Zuckernutzung verriet allerdings sinngemäß bereits beide gesuchten Bestandteile:
Er sprach davon, dass die Pflanze größer wird und Energie braucht. Dass kein
Tipp die vollständige Musterantwort wörtlich enthielt, beweist also keine
ausreichende didaktische Staffelung. Die korrekte Berücksichtigung genutzter
Hilfe muss weiterhin über die bestehende Bewertungslogik erfolgen; sie ersetzt
keinen hilfreichen, gestuften Hinweis.

Für genau diese vier serverseitig geplanten Aufgaben wurden daraufhin kurze
Hinweise festgelegt, die zum passenden Heftsatz beziehungsweise zum Vergleichen
der Aussagen führen. Das Ausgabeschema und die anschließende Validierung
verlangen den jeweiligen Hinweis unverändert; andere Themen werden davon nicht
erfasst. Ein weiterer einzelner isolierter Echtlauf mit dem festen künstlichen
Foto speicherte zwei OCR-Ergebnisse, Einstieg und eine automatische Folgeetappe.
Alle vier gespeicherten Hinweise entsprachen dem festen Vertrag, die passende
jeweilige Szenenreferenz blieb bis zur Antwort verborgen. Ein Test auf die
Abgabe und Bewertung von Antworten war das nicht. Die gemeldeten Kosten dieses
Laufs betrugen 0,001111 USD (Luna-OCR), 0,018096 USD (Sol-Gegenprüfung),
0,020724 USD (Sol-Einstieg) und 0,029112 USD (Sol-Folgeetappe), zusammen
**0,069043 USD**. Der dokumentierte Gesamtverbrauch aller künstlichen
Biologieläufe beträgt damit **0,754692 USD**. Diese enge Prüfung belegt weder
allgemein hilfreiche Hinweise noch die Abdeckung anderer Fächer und Quellen.

Eine lokale Prüfung der zwei festen Kurzantworten ergab außerdem: Die
Musterantworten „Wurzeln“ und „Wachstum und Energie“ werden als richtig
erkannt. Die ebenfalls inhaltlich passenden Formulierungen „mit den Wurzeln“
und „Energie und Wachstum“ bleiben `uncertain`; sie werden also nicht falsch,
aber auch nicht als selbstständig richtig gewertet. Diese Einschränkung bleibt
bewusst bestehen, weil der aktuelle Vertrag für erste Sachpakete keine
zusätzlichen Antwortvarianten vorsieht. Sie ist kein Beleg für eine allgemeine
semantische Antwortbewertung.

Ein automatisierter Chrome-Test bediente für jede der vier künstlichen Szenen
bei 390 Pixeln den Wechsel zum zweiten Schritt. Separat wurden vier Screenshots
der finalen Szene in einer lokalen Flutter-Vorschau bei 390 × 844 Pixeln
aufgenommen und visuell geprüft: [Wurzeln](evidence/auto-biology-scenes-2026-11-28/root.png),
[Zuckernutzung](evidence/auto-biology-scenes-2026-11-28/sugar.png),
[Lichtaufnahme](evidence/auto-biology-scenes-2026-11-28/stage-2.png),
[Wasserweg](evidence/auto-biology-scenes-2026-11-28/stage-3-final.png).
Diese Screenshots zeigen **Textkästen und Pfeile**, keine anschaulichen
Pflanzenmodelle. Sie stammen aus einer künstlichen Widgetvorschau, nicht aus
einem vollständigen Browserlauf der tatsächlichen Lernrunde. Eine vollständige
grafische Qualitäts- oder allgemeine Fachabnahme bleibt offen.
