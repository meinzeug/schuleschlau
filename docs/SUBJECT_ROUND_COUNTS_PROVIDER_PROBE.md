# Isolierte Anbieterprobe: fachbezogene Rundenzahl

Am 29.11.2026 wurde Integrationsstand `48a34aae` einmal pro künstlichem
Fachbeispiel auf dem Projektserver in einer separaten SQLite-Testdatenbank
geprüft. Die beiden erzeugten JPEGs waren durch feste SHA-256-Prüfsummen
gebunden; echte Kinderseiten und produktive Lernstände wurden nicht verwendet.
Der bestehende serverlokale OpenRouter-Schlüssel wurde ausschließlich im
Testprozess aus der Dienstumgebung geerbt. Eine Schlüsseldatei wurde nicht
angelegt. Die private Routendatei enthielt keine Schlüssel. Vor jedem
Workerdispatch prüfte der Test die tatsächlich reservierte Modellroute, den
einzelnen Upstream `azure` und die Reservierungsgrenze. Einstellungen und
Limits der produktiven Datenbank wurden nicht geändert.

- **Mathematik, Vorgabe 5:** Die echten Erkennungs- und Paketaufträge wurden
  abgeschlossen; die isolierte Datenbank enthielt eine gespeicherte Runde mit
  genau fünf Aufgaben. Drei Aufrufe über `openai/gpt-6-luna` und
  `openai/gpt-6.1-sol` kosteten laut Anbieter zusammen 0,023953 USD. Der
  ursprüngliche Test endete formal mit einem Fehler, weil er unabhängig vom
  Umfang des Materials eine weitere automatische Etappe verlangte. Der
  gespeicherte Plan hatte aber nur einen Block. Eine Mathe-Folgeetappe wurde
  daher nicht geprüft und der Aufruf nicht wiederholt.
- **Biologie, Vorgabe 2:** Die separate Probe bestand: zwei gespeicherte Runden,
  darunter eine automatisch vorbereitete Folgeetappe, enthielten jeweils genau
  zwei Aufgaben. Vier Aufrufe über dieselben Modelle kosteten laut Anbieter
  zusammen 0,050225 USD. Es wurden keine Antworten abgegeben.

Das sind technische Einzelfälle mit künstlichem Material und keine
repräsentative Qualitätsabnahme. Ein Browser- oder Android-Test fand nicht
statt. Beide Kostensummen sind tatsächliche, im isolierten Test gebuchte
Anbieterwerte; die Produktionsbuchhaltung wurde nicht verändert. Die
Testumgebung wurde anschließend entfernt. Die Fixture erlaubt bei dieser
Fachzahlprobe nun einen einzelnen vorgesehenen Block; der separate bestehende
Folgeetappentest verlangt unverändert eine zweite Etappe.
