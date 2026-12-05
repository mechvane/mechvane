# ADR 0005: Lernender Katalog – Wissenslücken, Themen-Dossiers und Reifegrad

- Status: **angenommen** (2026-12-04, Nutzer: Deckel 3 und Sofort-Einträge direkt auf `main` bestätigt; Rahmen am selben Tag: neue Themen automatisch
  aufnehmen, sofort recherchieren, Ziel v0.2)
- Entscheidet: wie Mechvane fehlendes Fachwissen erkennt, festhält und schrittweise vertieft, ohne dass Wissen in einem
  Agenten-Gedächtnis landet; Format von Lückenmeldung und Themen-Dossier, Reifegrad, Ablauf Sofort-Recherche und Vertiefung
- Bezug: [ADR 0002](0002-wissenskatalog-format.md) (Katalogformat, bleibt gültig), privater Bereich (`MECHVANE_KATALOG_EXTRA`),
  CAD-unabhängiger Kern (neuer Code ohne SolidCraft-Zugriff)

## Kontext

Der Katalog (ADR 0002) enthält einzelne, belegte Regeln und Kennwerte. Er wächst bisher nur entlang einer festen Themenliste.
Zwei Dinge fehlen:

1. **Lücken bei der Arbeit erkennen.** Findet ein Agent zu einer Konstruktionsfrage nichts im Katalog, geht das verloren. Er
   antwortet aus eigenem Wissen (unbelegt) oder legt etwas in sein Gedächtnis (nicht prüfbar, nicht teilbar).
2. **Themen statt Einzelregeln.** Eine Themenliste mit Häkchen weiß nicht, wie weit ein Gebiet erschlossen ist: ob es nur einen
   Überblick gibt, ob Kennwerte belegt sind, ob eine Zweitquelle sie bestätigt, ob eine Prüfung sie nutzt.

Wissen soll dort landen, wo es geprüft, versioniert und für alle Agenten abfragbar ist: im Katalog.

## Entscheidung

### 1. Drei Bausteine

| Baustein | Ort | öffentlich | Inhalt |
|---|---|---|---|
| **Lückenmeldung** | lokaler Ordner (siehe 2) | **nein** | Frage, gesuchte Größen, Geltungsbereich, freier Kontext, Verweis auf ein Dossier |
| **Themen-Dossier** | `katalog/themen/<id>.json` | ja (im Wheel) | Leitfragen eines Themas, ihre Einträge, offene Teilfragen |
| **Eintrag** | `katalog/eintraege/<bereich>/<id>.json` | ja | unverändert nach ADR 0002 |

Die Lückenmeldung hält fest, *dass und wo* Wissen gefehlt hat. Das Dossier hält fest, *was zu einem Thema gewusst werden soll und
wie weit es belegt ist*. Die Einträge tragen das Wissen selbst, mit Quellen.

### 2. Lückenmeldung (privat)

- Ablage: Ordner aus `MECHVANE_LUECKEN_DIR`, sonst das Datenverzeichnis des Nutzers (`~/.local/share/mechvane/luecken/`,
  unter Windows `%LOCALAPPDATA%\mechvane\luecken\`). Nie in das installierte Paket. Eine Datei `luecken.jsonl`, eine Zeile je Meldung.
- Felder: `id` (`l-JJJJMMTT-<6 Hex>`), `zeit` (UTC), `frage`, `gesuchte_werte` (Liste aus `name`, `einheit`, beides optional),
  `geltungsbereich` (Schlüssel wie im Eintrag, alle optional), `kontext` (Freitext, darf Projektdetails enthalten), `thema`
  (Dossier-`id` oder `null`), `status` (`neu`, `dossier`, `wartet`, `verworfen`).
- Der `kontext` verlässt die Lückenmeldung nie: Kein Dossier, kein Eintrag, kein Bericht übernimmt ihn.
- Wiederholte Meldungen zum selben Thema erzeugen neue Zeilen mit demselben `thema`. Ihre Zahl in den letzten 30 Tagen ist
  die **Nachfrage** des Themas.

### 3. Themen-Dossier (öffentlich)

Beispiel (die Eintrags-`id` ist erfunden):

```json
{
  "id": "kunststoff_schnappverbindungen",
  "titel": "Schnappverbindungen aus Kunststoff",
  "bereich": "konstruktion",
  "angelegt": "2026-12-04",
  "herkunft": "luecke",
  "leitfragen": [
    {"id": "f1", "frage": "Zulässige Dehnung beim Fügen je Kunststoff", "art": "wert",
     "status": "beantwortet", "eintraege": ["schnapphaken_zul_dehnung_basf"]},
    {"id": "f2", "frage": "Auslegung des Hakens (Biegebalken) aus Dehnung, Länge, Dicke", "art": "berechnung",
     "status": "offen", "eintraege": []}
  ],
  "verdrahtet_in": [],
  "siehe_auch": []
}
```

- `art`: `wert` (Kennwert mit Zahl), `regel` (Konstruktionsregel), `berechnung` (Formel oder Auslegungsweg).
- `status` einer Leitfrage: `offen`, `beantwortet` (mindestens ein Eintrag verknüpft), `keine_quelle` (gesucht, nichts Belastbares
  gefunden; mit `notiz`).
- `herkunft`: `luecke`, `backlog`, `nutzer`, `vorschlag` (von einem Agenten im Bericht vorgeschlagen), `gliederung` (aus der Gliederung eines Lehrbuchs, #269).
- **Allgemein formuliert:** Titel und Leitfragen beschreiben das Fachthema, nicht das Projekt, aus dem die Lücke kam. Das Dossier
  verweist nicht auf Lückenmeldungen (auch nicht über `id`s); die Zuordnung steht nur in der privaten Meldung (`thema`).
- Jede `id` in `eintraege` muss im Katalog existieren (Prüfung in den Tests).
- Private Dossiers dürfen im Ordner `MECHVANE_KATALOG_EXTRA/themen/` liegen, wie private Einträge.

### 4. Reifegrad: abgeleitet, nicht gesetzt

Der Reifegrad steht **nicht** im Dossier. Ein Werkzeug errechnet ihn aus den verknüpften Einträgen, damit ihn niemand
(Mensch oder Agent) ohne Beleg hochsetzen kann:

| Stufe | Bedingung |
|---|---|
| 0 `angelegt` | Leitfragen vorhanden, kein Eintrag verknüpft |
| 1 `ueberblick` | mindestens ein Eintrag verknüpft |
| 2 `kennwerte` | jede Leitfrage der Art `wert` hat einen Eintrag mit nicht leeren `werte` (oder `keine_quelle`) |
| 3 `zweitquelle` | jeder Eintrag mit `werte` ist durch eine zweite Quelle anderer Herkunft gestützt: zwei Quellen verschiedener Domains im Eintrag oder ein eigener Eintrag mit Beziehung `leitet_ab`/`gilt_fuer` darauf (Muster `<id>_zweitquelle`) |
| 4 `verdrahtet` | Stufe 3 und `verdrahtet_in` nennt mindestens eine Prüfung oder ein Werkzeug, das die Werte nutzt |

Eine Quelle zählt nach ihrer Website, nicht nach dem Hostnamen: `de.wikipedia.org` und `en.wikipedia.org` sind eine Quelle. Hat ein Dossier keinen Eintrag mit `werte` (nur Regeln), verlangt Stufe 3 die Zweitquelle für alle verknüpften Einträge (Ergänzung nach dem Review von PR #270; sonst stiege ein Dossier ohne Kennwerte und ohne Zweitquelle auf Stufe 3).

`verdrahtet_in` ändert nur eine geprüfte, von Hand gesichtete Änderung, nie ein unbeaufsichtigter Lauf. Erst ab Stufe 3 darf
ein Wert eine Schwelle von `check_design` treiben (wie bisher: neue Einträge treiben keine Schwelle).

### 5. Ablauf

1. **Lücke melden.** Findet ein Agent nichts, ruft er das MCP-Werkzeug `knowledge_gap` auf. Es schreibt die Meldung und gibt
   zurück: passende Katalogeinträge (`katalog.query`), passende Dossiers (Wortüberschneidung in Titel und Leitfragen, höchstens
   drei) und ob der Wochendeckel noch Platz hat. Passt ein Dossier, setzt der Agent `thema` darauf; sonst schlägt er eine neue
   `id` vor. Die Zuordnung ist einfach und nachvollziehbar (Wortvergleich); ein Ähnlichkeitsurteil per Modell kommt höchstens später.
2. **Sofort-Recherche** (in der laufenden Sitzung): höchstens **ein neues Dossier und drei Einträge je Lücke**. Die Einträge
   folgen den Regeln von ADR 0002 (`pruefstatus` `offen`, Quelle mit wörtlichem Zitat) und bestehen vor dem Commit dieselben
   Prüfungen wie nachts (Schema, Quellenprüfung, Dossier-Prüfung). Mehr Tiefe wird als offene Leitfrage notiert, nicht sofort
   recherchiert.
3. **Vertiefung** (in Leerlauf- oder geplanten Zeiten): Ein Skript wählt die nächsten offenen Leitfragen aus, nicht das Modell.
   Rangfolge: Nachfrage hoch, Reifegrad niedrig, dann ältestes Dossier zuerst. Der Lauf beantwortet die zugewiesenen Leitfragen
   mit neuen Einträgen, setzt ihren `status`, darf je Dossier höchstens zwei neue Leitfragen ergänzen und ändert sonst nichts am
   Dossier (keine gelöschten Leitfragen, kein `verdrahtet_in`).
4. **Neue Themen automatisch, mit Deckel:** höchstens **drei neue Dossiers je Kontingentwoche** (Freitag 12:00 UTC), gezählt aus
   der Git-Historie (neu angelegte Dateien unter `katalog/themen/`), gleich ob aus einer Sitzung oder einem nächtlichen Lauf.
   Dossiers mit `herkunft` `gliederung` (Import aus einer Lehrbuch-Gliederung in Wellen, die der Nutzer freigibt, #269) zählen
   nicht mit (Nutzer 2026-12-04).
   Darüber bekommt die Meldung `status` `wartet`, der Nutzer eine Nachricht, und das Thema wartet auf die nächste Woche oder
   eine Freigabe.

### 6. Werkzeuge (Python-Standardbibliothek, ohne SolidCraft)

- `mechvane/themen.py` (Kommandozeile `python3 -m mechvane.themen status|naechste|deckel|pruefen`): `load`, `validate`, `reifegrad(dossier, katalog)`, `kandidaten(frage)`, `naechste(n)` (Rangfolge aus 5.3),
  `deckel()` (Zahl neuer Dossiers der Woche, nur im Git-Checkout; ohne Git kein Deckel).
- MCP: `knowledge_gap` (melden, Kandidaten, Deckel) und `knowledge_topic` (Dossier mit errechnetem Reifegrad und offenen
  Leitfragen lesen). Einträge und Dossiers anlegen bleibt Dateiarbeit im Repo bzw. im privaten Ordner; ein schreibendes
  MCP-Werkzeug für Nutzer ohne Repo ist nicht Teil dieser Entscheidung.
- Das Wheel bekommt `katalog/themen/*.json` dazu (`package-data`), damit `knowledge_topic` und die Kandidatensuche auch nach
  `pip install` funktionieren.


## Folgen

- Fehlendes Wissen wird zur Aufgabe statt zu einer unbelegten Antwort; was ein Agent einmal gesucht hat, ist für alle
  Agenten im Katalog abfragbar.
- Der Reifegrad macht sichtbar, welche Themen nur angerissen sind; er lässt sich nicht ohne Beleg erhöhen.
- Projektdetails bleiben lokal: Nur die Lückenmeldung trägt Kontext, und sie wird nie veröffentlicht.
- Mehr Daten unter `katalog/`: Dossiers sind klein (einige hundert Byte), das Wheel wächst kaum.
- Prüfungen in den Tests: Schema der Dossiers, Verweise auf vorhandene Einträge, Reifegrad an Beispielen, Deckel, keine
  Lückenmeldung im Export und im Wheel.

## Verworfene Optionen

- **Lücken und Themen im Agenten-Gedächtnis:** nicht prüfbar, nicht teilbar, nicht versioniert. Vom Nutzer ausdrücklich ausgeschlossen.
- **Reifegrad als Feld im Dossier:** Ein Lauf könnte ihn ohne Beleg hochsetzen; abgeleitet ist er billig zu rechnen.
- **Das Modell wählt die nächsten Themen selbst:** nicht nachvollziehbar und nicht prüfbar, ob der Auftrag erfüllt wurde.
- **Lückenmeldungen öffentlich im Katalog:** Kontext enthält Projektdetails.
