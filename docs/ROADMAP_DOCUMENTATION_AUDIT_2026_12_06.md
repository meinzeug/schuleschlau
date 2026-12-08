# Abgleich der Nutzer- und Betriebsdokumentation · 06.12.2026

**Quellstand:** `7ca93aa4b50b82e0d82199aeed92a8e5421b518c` vor dem
Dokumentationsabgleich. **Geprüft durch:** technische Projektassistenz.
**Öffentlich beobachteter Stand:** `1.38.176`, Build `331` laut
[Releaseprotokoll](STATUS.md), Quellcommit
`a4bd7474ae192ba0c7f7e12a34ea33a5d43cac7f` laut öffentlichem Healthcheck.
Repository- und Auslieferungsstand sind nicht dasselbe.

| Einstieg | Ergebnis dieses Abgleichs |
| --- | --- |
| [README](../README.md) und [Familienanleitung](FAMILY_GUIDE.md) | Hintergrundvorbereitung und bewussten Lernbeginn getrennt beschrieben. Fachvorgabe und Ausnahmen mit der Oberfläche und dem Datenvertrag abgeglichen. Der lokale Start verwendet ein eigenes Datenverzeichnis und einen Schlüssel außerhalb von Git. Die Menütexte für Kinderexport und Familienexport stimmen mit der Flutter-Oberfläche überein. |
| [Einrichtung](INSTALLATION.md) und [Anbieter](PROVIDERS.md) | Die Einschränkungen des künstlichen OpenRouter-Free-Einrichtungsauftrags sind keine Aussage über den Anbieter einer bestehenden Installation. Der datierte [Anbieterprobebericht](SUBJECT_ROUND_COUNTS_PROVIDER_PROBE.md) belegt zwei eng begrenzte Fachfälle; er belegt weder sämtliche Planer noch die heute laufende Anbieterkonfiguration. Die ältere Aussage im Releaseprotokoll zur damals noch offenen Probe bleibt historisch. |
| [Lernmodell](LEARNING_MODEL.md) | Technik und Hilfe werden nicht als Kompetenz gewertet. Zeitvorgaben sind Mindestziele, keine Obergrenze für freiwilliges Üben. Quellbestätigung, Vorbereiten und Lernen sind getrennte Schritte. |
| [Betrieb](OPERATIONS.md) | Nach einer fehlgeschlagenen Aktivierung startet der Fehlerpfad vorherige Dienste nicht automatisch, auch nicht bei unverändertem Schema. Änderung mit dem Aktivierungscode und 16 lokalen Fällen mit simulierter Prozesssteuerung abgeglichen. Die Zuständigkeit für Neustart, Rückweg und Wiederherstellung bleibt beim Betrieb. |
| [Datenschutz](https://schuleschlau.dorfspy.de/api/legal/privacy) und [Impressum](https://schuleschlau.dorfspy.de/api/legal/imprint) | Öffentlich ohne Anmeldung und JavaScript als HTML erreichbar (HTTP 200). Beide Seiten weisen darauf hin, dass Betreiberangaben noch unvollständig sind. Keine neue Kontaktadresse eingetragen. Das ist keine Rechts- oder Datenschutzfreigabe. |
| [Healthcheck](https://schuleschlau.dorfspy.de/api/health) und [Direct-APK](https://schuleschlau.dorfspy.de/downloads/schulpilot-android.apk) | Healthcheck HTTP 200; APK per HEAD erreichbar. Bytes, aktuelle APK-Signatur, Installation und Update wurden bei diesem Dokumentationsabgleich nicht erneut geprüft. Aus einem gebauten Play-AAB folgt keine Play-Veröffentlichung. |

## So wird die verbleibende Abnahme protokolliert

Vorbereitete Unterlagen: [Familienkarte](acceptance/FAMILY_TASKS.md),
[Technikkarte](acceptance/TECHNICAL_TASKS.md) und
[Beobachtungsschlüssel für die Testleitung](acceptance/EVALUATOR_KEY.md).
Die Familienkarte zuerst ohne Anleitung verwenden; danach den Versuch
mit Anleitung getrennt erfassen. Die Unterlagen schließen die Abnahme
nicht ab.

- **Neue technische Person:** Anhand von [README](../README.md) und
  [Einrichtung](INSTALLATION.md) eine frische lokale Installation mit eigener
  Testdatenbank, Schlüssel und Datenablage aufsetzen. Nach erfolgreicher
  Einrichtung Versionscheck und einen simulierten Betriebsfehler anhand des
  [Handbuchs](OPERATIONS.md) nachvollziehen. Nur mit künstlichen Daten
  arbeiten; keine Produktivsysteme für die Abnahme ändern.
- **Testfamilie mit künstlichen Daten:** Anhand der
  [Familienanleitung](FAMILY_GUIDE.md) eine Seite abgeben und Quellenprüfung,
  bewussten Lernbeginn, Umgang mit einer unklaren Bewertung, Rückmeldung und
  Export nachvollziehen. Löschdialog und Folgen separat in einem entbehrlichen
  Testkonto prüfen. Keinen echten Familienzugang für den Test verwenden.
- **Vor dem Abhaken:** Ausführende Person, Datum, Quellrevision, Testgerät und
  beobachtetes Ergebnis für beide Wege festhalten. Fehlende Betreiberangaben
  durch die verantwortliche Stelle tatsächlich ergänzen lassen, sofern für
  die gewählte Freigabestufe erforderlich. Eine neue technische Person und
  eine Testfamilie haben die aktuelle Anleitung in diesem Durchgang noch nicht
  unabhängig erprobt. Die Roadmap-Abnahme bleibt deshalb offen.
