# Profilfoto: Berechtigung beim Download

Ein künstlicher PostgreSQL-Test zeigte, dass ein Profilfoto nach einem während
des Dateilesens bereits bestätigten Sitzungswiderruf noch ausgeliefert wurde.
Der Download liest Bildbytes weiterhin ohne langfristige Kontosperre. Vor der
Freigabe der bereits gelesenen Bytes werden Benutzer und Sitzung erneut über
den bestehenden nicht wartenden Guard geprüft; außerdem müssen Fotorevision
und Bildhash weiterhin dem gelesenen Stand entsprechen. SQLite nimmt dafür
zunächst eine kurze Schreibsperre.

Synthetische PostgreSQL-Rennen prüfen Widerruf und Kontodeaktivierung sowie
Fotoersatz und -löschung während des Lesens. Gewinnt die finale Freigabe die
Sperren, warten Widerruf beziehungsweise Fotolöschung bis diese Transaktion
endet. Eine bereits freigegebene Antwort kann ein späterer Widerruf nicht
zurückholen. Diese Tests betreffen ausschließlich eigene Profilfotos; sie
belegen nicht die Absicherung anderer privater Downloads.
