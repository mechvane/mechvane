# Plugin `mechvane-checks` (U2 #220, U3 #221)

Gerüst für alle Mechvane-Regeln als Plugin (U3, #221; Zuschnitt im Plan-Kommentar von #221). Heute portiert: `hole_edge_distance`, `horizontal_hole`, `hole_depth_ratio` (Schritt 2a), `countersink_clearance`, `printability`, `pocket_corner_radius`, `undercut` (Schritt 2b), `min_wall_thickness` (Schritt 2c). Es fehlen `thread_depth` und `heat_set_insert` (brauchen `model.threads`, SolidCraft-Ticket 6174). Aufbau: `src/common.rs` (Vektoren, Zylindergruppen, Lochklassifikation), ein Modul je Regel (`edge_distance.rs`, `horizontal_hole.rs`, `hole_depth_ratio.rs`, `countersink_clearance.rs`, `printability.rs`, `pocket_corner_radius.rs`, `undercut.rs`, `min_wall_thickness.rs`, gemeinsame Abstände in `hole_distances.rs`), `src/lib.rs` mit einem Entry je Regel und dem Entry `all-rules` (Parameter `profile` `fdm_0.4`/`cnc_alu`, `build_direction`; führt alle portierten Regeln aus, Ergebnis je Regelname wie `design_rules.check`). Eine neue Regel: Modul anlegen, Entry in `lib.rs` und `plugin.json`, in `all_rules` aufnehmen, im Tor vergleichen.

Ursprung (U2): Die Mechvane-Regel `hole_edge_distance` (Randabstand von Bohrungen und Langlochenden) als Befehls-Plugin für
SolidCraft 0.50 (`commands@0.2`, Entry `hole-edge-distance`, Wirkung `read`). Port von `mechvane/design_rules.py`
(`_extract_holes`, `_check_body` Regel 1) und den Helfern aus `mechvane/geometry.py`; die Python-Fassung ist das
Pflichtenheft.

- **Bauen:** `./build.sh` (rustup mit Target `wasm32-unknown-unknown`, `wasm-tools`; `PATH=$HOME/.cargo/bin:$PATH`),
  ergibt `mechvane-checks/mechvane-checks.wasm` und `mechvane-checks.zip` (beide nicht im Repo).
- **Prüfen:** `solidcraft-cli plugin check mechvane-checks`.
- **Tor:** `SOLIDCRAFT_CLI=… python3 plugins/checks/gate.py [teil …]` baut die vier Referenzteile und die zwei Gegentests unter `tests/`, führt das
  Plugin aus und vergleicht mit den Baselines `tests/reference/design_rules/<teil>.<profil>.json` (Fläche, Status,
  Wert, Schwelle, Punkt, Katalogeintrag) und mit `design_rules.check` in derselben Sitzung (ganzer Befund mit
  Meldung, Quelle und Zitat). Gibt die Laufzeit je Teil aus. Nicht Teil von `tests/mechvane/check.py`, damit dieses
  nicht länger wird und ohne Rust läuft.
- **Installieren:** nur über die CLI oder die App, nie aus einer MCP-Sitzung:
  `solidcraft-cli exec plugin.install '{"path":"mechvane-checks.zip","dry_run":true}'`, dann mit `approval`.
- **CI:** `.github/workflows/plugin.yml` (Linux und Windows, läuft nur im öffentlichen Repo; seit 2026-11-28 aktiv).

## Quelle

Der Befund trägt `source` wie `design_rules.check` (`entry`, `titel`, `url`, `stelle`, `zitat` aus der ersten
Quelle des Katalogeintrags `randabstand_bohrung_kante`). Der Eintrag wird beim Bauen per `include_str!` aus
`katalog/eintraege/schrauben/` eingelesen: Der Katalog bleibt die einzige Quelle, das Plugin braucht zur Laufzeit
keinen Dateizugriff und keine weitere Berechtigung, und der Eintrag ist rund 3 KB groß. Nach einer Änderung am
Eintrag neu bauen.

## Abweichungen von der Python-Fassung

- **Probe ohne Schnitt:** `classify_hole_groups` ordnet unklare Zylindergruppen mit einem kleinen Kugelschnitt
  knapp außerhalb der Wand ein. Eine `read`-Entry darf nicht schneiden; das Plugin fragt stattdessen
  `inspect.classify_points` (für read-Entries ohne Freigabe erlaubt), ob derselbe Punkt im Material liegt
  (`inside`: Bohrung, `outside`: Zapfen). Meldet der Host `on` oder scheitert die Abfrage, gilt wie in Python der
  geometrische Rückfall. Das ist in 0.50 häufig nötig, weil Zylinderflächen keine Normale tragen: Löcher in der
  Grundskizze eines einfachen Extrudes ordnet sonst nur der Rückfall ein, und der hält sie für Zapfen (Befund des
  Opus-Reviews in PR #241; Gegentests `tests/skizzenloch`, `tests/scheibe`, rot ohne Probe, grün mit).
- **Ohne Gewinde:** `model.threads` ist in SolidCraft 0.50 nicht als `read_only` markiert (`cmd/inspect.rs`, auch in
  der Nightly vom 2026-11-27) und wird einer `read`-Entry verweigert. Innengewinde helfen deshalb nicht bei der
  Einordnung; der Code dafür bleibt.
- Sacklöcher und Gewindezuordnung gehören zu anderen Regeln und fehlen.

Wörtlich portiert, aber von den Referenzteilen nicht abgedeckt: Senkungsausnahme (`:cbore:`), offene Rundung ohne
Wand in Reichweite, Rückfall über die Bounding Box (prüft wie Python nur x und y).

## Limits

Gemessen am 2026-11-28 (Linux, 0.50.0): Laufzeit 90–150 ms je Teil; das Gehäuse (35 Flächen, 72 Kanten) braucht
10–20 Mio. Fuel, 2 MiB Speicher reichen. Der Aufwand wächst mit Löcher × Flächen × Kanten; gesetzt sind
`fuel` 1e9, `memory_mib` 16, `deadline_ms` 10000.

## Profile und Schwellen (Schritt 2a)

- **Profile:** `mechvane/data/design_profiles.json` ist die einzige Quelle, `design_rules.py` lädt sie, das Plugin bettet sie
  per `include_str!` ein. Eine Änderung dort braucht einen neuen Plugin-Bau (der Workflow läuft bei Änderung der Datei).
- **Schwellen** aus dem Katalog (`fdm_liegende_bohrungen_tropfenform`, `bohrungstiefe_fraesen_hubs`) werden wie in Python
  nach Namensteil gesucht (`grenzdurchmesser`, `typisch machbare`), mit denselben Rückfallwerten.
- **Tor:** Alle portierten Regeln werden für beide Profile gegen `design_rules.check(verbose=True)` verglichen, dazu der
  Entry je Regel gegen `all-rules`. Der Gegentest `tests/lochregeln.build.json` löst je einen Befund von `horizontal_hole`
  (fdm) und `hole_depth_ratio` (cnc) aus; `MUST` im Tor schreibt die Zahl vor, damit leer gegen leer nicht besteht.

## Abweichungen (Schritt 2a)

- **Tiefenausdrücke:** `geometry.eval_length` fragt für Ausdrücke `expr.evaluate`; SolidCraft verweigert das einem
  `read`-Entry (nicht `read_only` markiert bis 0.60, und die Verweigerung beendet den Lauf). Das Plugin versteht Zahlen und
  „<Zahl> mm“, sonst gilt die geometrische Länge wie bei einem gescheiterten Aufruf in Python. Weicht ab, wenn eine
  Sacklochtiefe als Parameterausdruck kürzer ist als die gemessene Länge.
- **`model.threads`:** weiter nicht lesbar (SolidCraft-Ticket 6174). Betrifft `thread_depth` und `heat_set_insert` (Schritt 2b) und, wie
  schon seit U2, die Lochklassifikation: Ein Gewindeloch mit uneindeutiger Zylindergruppe kann in Rust anders eingeordnet werden als in
  Python, was auch `horizontal_hole` und `hole_depth_ratio` betrifft.
- **Gespeichertes Profil:** Ohne Parameter `profile` nimmt das Plugin `fdm_0.4`; Python nimmt zuerst das im Teil gespeicherte Profil
  (`save_rules`). Das Tor übergibt das Profil immer. Nachziehen in Schritt 2b (gespeichertes Profil lesen).
- **Nicht im Tor geprüft:** `min(Tiefe, Länge)` bei `hole_depth_ratio` und Tiefenausdrücke jenseits von „<Zahl> mm“ (Cbore-Ausnahme, Texttiefe `„30 mm“` und `build_direction` sind über `tests/lochregeln2.build.json` und Zusatzläufe in `gate.py` abgedeckt; gegenläufige Sacklöcher bei `min_wall_thickness` über `tests/wandstaerke2.build.json`).

## Schritt 2b: Flächenregeln

- Meldungen drucken Zahlen wie Python (`py_float`, `py_str` in `common.rs`: `1e-05`, `[0.0, 0.0, -1.0]`, Richtung „+Z ([0, 0, 1])“); gegen Python an 21 Zahlen geprüft.
- `countersink_clearance` bleibt still: Seit SolidCraft 0.40 kerbt die Senkung die Nachbarwand nicht mehr, die Fläche `csink:base` entsteht nicht. Das Tor prüft eine Senkung im Taschenboden neben der Wand (0 Befunde auf beiden Seiten, fängt eine Rückkehr des Kerbens ab); der Fehlerfall selbst ist nicht herstellbar.
- Der Gegentest `tests/flaechenregeln.build.json` löst Überhang und Kleinloch (fdm), acht Taschenecken (vier scharf, vier mit R 0,8) und zwei Hinterschnitte (cnc: Flanschunterseite und die Fläche der Senkung) aus; fdm meldet dazu drei Überhänge (Flansch, Senkungsfläche, Kleinloch).
- `pocket_corner_radius` meldet scharfe Kanten mit `location.edge` statt `face`.

## Schritt 2c: Wandstärke

`min_wall_thickness` (Entry `min-wall-thickness`): Wand je Loch zum Rand, Steg zwischen Löchern (koaxiale Paare und Paare ohne Überlappung im Achsbereich entfallen) und kleinste Körpermaße. Die Abstandsrechnung teilt sich `hole_distances.rs` mit `hole_edge_distance`. Angleichung an Python: Ein Loch mit Senkung (`:cbore:`) überspringt nur seinen Randabstandsbefund, die Wandrechnung läuft weiter. Testteil `tests/wandstaerke.build.json` (dünner Steg, Gegenbohrung, loses Blech, Bosse mit Bohrung); das Tor vergleicht gegen Python und die Referenzwerte unter `tests/reference/design_rules/`.
