# Plugin `mechvane-bolted` (U4, #222)

Verschraubung in einem Schritt: bohrt alle Bauteile auf der Schraubenachse, setzt Schraube, Scheiben und Mutter aus der
Normteilbibliothek von SolidCraft ein und verbindet sie. Ein Aufruf ist ein Schritt im Rückgängig-Verlauf; ein Fehler rollt
alles zurück. Eigenes Paket neben `mechvane-checks`, damit dessen Freigabe keinen Befehl enthält, der das Modell ändert.

- **Bauen:** `./build.sh` (wie `plugins/checks`, gleiche WIT). **Tor:** `SOLIDCRAFT_CLI=… python3 plugins/bolted/gate.py [fall …]`,
  Sollwerte vorher gerechnet, Ablehnungen müssen das Modell unverändert lassen. Grün auf SolidCraft 0.67.0, 0.68.0, 0.69.1, 0.73.0 und 0.80.0.
- **Aufruf** `bolted-connection`: `at` (ebene Fläche, Skizzenpunkt oder kreisrunde Kante, dann deren Mitte; ist sie offen wie bei einer
  Flanschbohrung, geht nur ein Lochkreis), `size` M3 bis M12,
  `connection` `through`/`blind`, `head` `cap`/`countersunk`, `recess`, `washer_head`, `washer_nut`, `fit`, `material`,
  `count` mit `circle_diameter` und `start_angle` (Lochkreis), `grade`, `name`.

## Was von wem kommt

| Von SolidCraft | Von Mechvane |
|---|---|
| Normteile, Längenreihe, Kopfsenkung, Sitz und Gelenk (`parts.*`, `solid.hole`) | welche Bauteile die Achse trifft und ob sie sich berühren (`view.pick`, `inspect.classify_points`) |
| Strahlschnitt, Überschneidungsprüfung | Schraubenlänge für den ganzen Stapel, Einschraubtiefe nach Werkstoff mit Quelle |
| ein Undo-Schritt, Rückrollen | Abbruch oder Warnung nach der Liste unten |

## Abbruch und Warnung

- **Abbruch, nichts bleibt stehen:** Überschneidung mit einem fremden Teil, Schraubenkopf in einer Wand, Schraubenspitze stößt hinter dem Stapel an,
  gekreuzte Schrauben, Auflagefläche nicht eben, schräg oder zu weniger als der Hälfte vorhanden, weniger als 0,5 mm Wand neben der Bohrung, weniger als 1 mm unter dem versenkten Kopf, zu wenig
  Tiefe für das Sackloch, zwei Schrauben ineinander, Schraube länger als 10 · d, Sackloch mit 10.9 oder 12.9 (die Tabelle der Einschraubtiefen
  gilt bis 8.8), zwei Kopien desselben Bauteils aufeinander. Die Grenzen 0,5 mm und 1 mm sind eigene Festlegungen, keine Norm.
- **Warnung im Ergebnis (`warnings`):** Randabstand unter 1,5 × Bohrung (wie `mechvane check`), Kopf, Scheibe oder Mutter nicht rundum
  unterstützt, Senkung seitlich offen, Bauteil mehrfach platziert (die Bohrung erscheint in jeder Kopie), Netzkörper nicht prüfbar.

## Rechnung

- **Durchgang:** Länge ≥ Klemmlänge + Scheiben + Mutterhöhe + 2 Steigungen, dann die nächste Länge der Bibliothek, höchstens 10 · d (Ende der Normreihen).
- **Sackloch:** Länge ≥ Klemmlänge + Faktor · d (`mechvane/data/thread_engagement.json`, dieselbe Tabelle wie `mechvane check`);
  Gewinde 2 Steigungen tiefer als die Schraube, Bohrung um den Grundlochüberhang e1 nach DIN 76-1 tiefer (dieselbe Datei), Bohrspitze 118°, 1 mm Boden.
  Ohne bekannten Werkstoff wird abgelehnt, Kunststoff verweist auf Einsätze.

## Grenzen

- Das Ergebnis folgt einer später verschobenen Bohrung nicht (SolidCraft #1221), auch die Lage am Skizzenpunkt ist fest.
- Arbeitet auf den Körpern des offenen Modells. Verknüpfte Teiledateien bleiben bei `bolted_connection` (Python).
- Zählt nur sichtbare Teile. Der Zugang für Werkzeug und Hand wird nicht geprüft: In einem geschlossenen Kasten sitzt die Mutter im Hohlraum.
- Senkkopf: unter dem Kegel wird kein Mindestrest verlangt.
- Rand, Wand und Kopfraum werden mit Strahlen in 24 Richtungen und mehreren Tiefen gemessen (bis 2 mm Abstand, bei vielen Schrauben gröber);
  sehr schmale Durchbrüche oder Rippen dazwischen können fehlen.
- Höchstens 215 Bohrungen und Stellen je Aufruf, Skizzenpunkte zählen doppelt (SolidCraft erlaubt einem Plugin 256 Befehle). 36 × M6 durch zwei Teile dauern rund 10 s.
- Keine Gewindeeinsätze, kein Festigkeitsnachweis nach VDI 2230.
- Eine Scheibe unter dem Kopf geht nur ohne Senkung.
- Upstream entsteht „Hole Series“ (SolidCraft #23888); erscheint das, den Bohrteil ablösen.
