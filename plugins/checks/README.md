# Plugin `mechvane-checks` (U2 #220, U3 #221)

Gerüst für alle Mechvane-Regeln als Plugin (U3, #221; Zuschnitt im Plan-Kommentar von #221). Heute portiert: `hole_edge_distance`, `horizontal_hole`, `hole_depth_ratio` (Schritt 2a), `countersink_clearance`, `printability`, `pocket_corner_radius`, `undercut` (Schritt 2b), `min_wall_thickness` (Schritt 2c), `thread_depth` und `heat_set_insert` (Schritt 2d): damit sind alle zehn Regeln von `design_rules.check` portiert. Aufbau: `src/common.rs` (Vektoren, Zylindergruppen, Lochklassifikation), ein Modul je Regel (`edge_distance.rs`, `horizontal_hole.rs`, `hole_depth_ratio.rs`, `countersink_clearance.rs`, `printability.rs`, `pocket_corner_radius.rs`, `undercut.rs`, `min_wall_thickness.rs`, `thread_depth.rs`, `heat_set_insert.rs`, gemeinsame Abstände in `hole_distances.rs`), `src/lib.rs` mit einem Entry je Regel und dem Entry `all-rules` (Parameter `profile` `fdm_0.4`/`cnc_alu`, `build_direction`; führt alle portierten Regeln aus, Ergebnis je Regelname wie `design_rules.check`). Eine neue Regel: Modul anlegen, Entry in `lib.rs` und `plugin.json`, in `all_rules` aufnehmen, im Tor vergleichen.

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
- **Ohne Gewinde (nur unter 0.50 bis 0.60):** `model.threads` ist in SolidCraft 0.50 nicht als `read_only` markiert (`cmd/inspect.rs`, auch in
  der Nightly vom 2026-11-27) und wird einer `read`-Entry verweigert. Innengewinde helfen deshalb nicht bei der
  Einordnung; der Code dafür bleibt.
- Sacklöcher und Gewindezuordnung sind mit Schritt 2d (`thread_depth`, `heat_set_insert`) enthalten.
- **Kopien von Verrundungen (#229):** Muster- und Spiegelkopien einer Kehlnaht verlieren in SolidCraft den `:blend(...)`-Namen. `classify` erkennt sie wie `geometry._is_copied_blend_group` am Radius der kopierten Verrundung (aus deren Flächen oder Definition). Ein parametrischer Radius ohne Fläche, den Python mit `expr.evaluate` auflöst, gilt im Plugin als unbekannt (der Befehl ist für `read`-Entries gesperrt); die Gruppe bleibt dann, was die übrigen Regeln aus ihr machen.

Wörtlich portiert, aber von den Referenzteilen nicht abgedeckt: Senkungsausnahme (`:cbore:`), offene Rundung ohne
Wand in Reichweite, Rückfall über die Bounding Box (prüft wie Python nur x und y).

## Limits

Gemessen am 2026-11-28 (Linux, 0.50.0): Laufzeit 90–150 ms je Teil; das Gehäuse (35 Flächen, 72 Kanten) braucht
10–20 Mio. Fuel, 2 MiB Speicher reichen. Gesetzt sind `fuel` 5e9,
`memory_mib` 16, `deadline_ms` 10000. Der Aufwand wächst etwa mit der Zahl der Löcher: 625 Löcher in einer Platte brauchen rund 0,5 Mrd. Fuel
und 10 MiB (mechvane/mechvane#11), 196 schräge Löcher neben einer Fase 0,26 Mrd. Darüber begrenzt zuerst der Speicher (Platte mit 1024 Löchern: 15,2 MiB).
Bevor er voll ist, endet der Lauf mit „this part is too large for one run“ und dem, was hilft (`room` in `common.rs`; `MEMORY` dort gleich `memory_mib`,
ein Rust-Test vergleicht beide). Nicht immer reicht der Speicher noch
für diese Worte: Bei 1089 Löchern und in `cnc_alu` bei 529, 552, 625 und 650 Taschen meldet sich SolidCraft selbst, ebenso bei einer Kantenliste
über 1 MiB (Platte mit 1600 Löchern). Ein Ergebnis über
1 MiB verwirft SolidCraft samt Lauf: Dann fehlen die bestandenen Befunde, `ok_count` zählt sie und `left_out` sagt es (wie `design_rules.check`
ohne `verbose`).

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
- **`model.threads`:** unter 0.50 bis 0.60 nicht lesbar (SolidCraft-Ticket 6174), seit 0.62 schon (Schritt 2d; das Plugin verlangt mindestens 0.69). Betrifft ältere Hosts und, wie
  schon seit U2, die Lochklassifikation: Ein Gewindeloch mit uneindeutiger Zylindergruppe kann in Rust anders eingeordnet werden als in
  Python, was auch `horizontal_hole` und `hole_depth_ratio` betrifft.
- **Gespeichertes Profil:** seit dem U3-Abschluss (unten) gelesen: Parameter, sonst gespeichertes Profil, sonst Standard des Entries.
- **Nicht im Tor geprüft:** `min(Tiefe, Länge)` bei `hole_depth_ratio` und Tiefenausdrücke jenseits von „<Zahl> mm“ (Cbore-Ausnahme, Texttiefe `„30 mm“` und `build_direction` sind über `tests/lochregeln2.build.json` und Zusatzläufe in `gate.py` abgedeckt; gegenläufige Sacklöcher bei `min_wall_thickness` über `tests/wandstaerke2.build.json`).

## Schritt 2b: Flächenregeln

- Meldungen drucken Zahlen wie Python (`py_float`, `py_str` in `common.rs`: `1e-05`, `[0.0, 0.0, -1.0]`, Richtung „+Z ([0, 0, 1])“); gegen Python an 21 Zahlen geprüft.
- `countersink_clearance` bleibt still: Seit SolidCraft 0.40 kerbt die Senkung die Nachbarwand nicht mehr, die Fläche `csink:base` entsteht nicht. Das Tor prüft eine Senkung im Taschenboden neben der Wand (0 Befunde auf beiden Seiten, fängt eine Rückkehr des Kerbens ab); der Fehlerfall selbst ist nicht herstellbar.
- Der Gegentest `tests/flaechenregeln.build.json` löst Überhang und Kleinloch (fdm), acht Taschenecken (vier scharf, vier mit R 0,8) und zwei Hinterschnitte (cnc: Flanschunterseite und die Fläche der Senkung) aus; fdm meldet dazu drei Überhänge (Flansch, Senkungsfläche, Kleinloch).
- Seit #397: gewölbte Überhänge über `inspect.overhang.report` (nur lesend, steht im Manifest; Warnung, Bohrungen ausgenommen) und Taschenecken mit Radius aus der Skizze über `inspect.machinability` (`setups` = Werkzeugrichtung). Gegentest `tests/rundungen`, auch für ein Gewinde durch zwei Laschen (`longest_run`).
- `pocket_corner_radius` meldet scharfe Kanten mit `location.edge` statt `face`.

## Schritt 2c: Wandstärke

`min_wall_thickness` (Entry `min-wall-thickness`): Wand je Loch zum Rand, Steg zwischen Löchern (koaxiale Paare und Paare ohne Überlappung im Achsbereich entfallen) und kleinste Körpermaße. Die Abstandsrechnung teilt sich `hole_distances.rs` mit `hole_edge_distance`. Angleichung an Python: Ein Loch mit Senkung (`:cbore:`) überspringt nur seinen Randabstandsbefund, die Wandrechnung läuft weiter. Testteil `tests/wandstaerke.build.json` (dünner Steg, Gegenbohrung, loses Blech, Bosse mit Bohrung); das Tor vergleicht gegen Python und die Referenzwerte unter `tests/reference/design_rules/`. Seit #397 auch Wände ohne Bohrung über `inspect.machinability` (nur lesend, steht dafür im Manifest; `inspect.thickness` misst mehr, schaltet aber die Farbanalyse im Fenster ein). Gegentests `tests/ecken`, `tests/zapfen`, `tests/schale`. Seit #407 tastet `thin_radial_walls` wie in Python radial um jede Bohrung (geneigte und gewölbte Flächen, Langlochenden, quer liegende Bohrungen); Prüfteil `tests/wandschraeg`. Ein Lauf darf 256 Befehle geben: Die Messung bündelt alle Bohrungen eines Körpers und läuft zuletzt, mit den Befehlen, die die übrigen Regeln übrig lassen; reichen sie nicht, steht je Körper eine Warnung im Ergebnis (Python kennt die Grenze nicht). Alle Feature-Definitionen und die Wände ohne Bohrung holt je ein Befehl (`timeline.inspect` mit `features`, deshalb ab SolidCraft 0.69; #422). Das Tor prüft 100, 225 und 625 Bohrungen, 225 schräge, 40 und 90 Körper.

## Schritt 2d: Gewinde und Einsätze (#221)

- `thread_depth` (Entry `thread-depth`, beide Profile): Einschraubtiefe `thread_depth_factor × d` für Gewindelöcher (Bezeichnung aus dem angepassten Gewinde, sonst aus dem Feature-Feld `thread`, sonst über die Kernlochtabelle) und eine Warnung für Sacklöcher ohne Gewinde. `heat_set_insert` (Entry `heat-set-insert`, nur `fdm_0.4`): Vorlochdurchmesser und Mindesttiefe der Ruthex-Einsätze für Löcher, die als Einsatz markiert sind (Feature-Felder, Name wie `insert`/`ruthex`, Profilliste); die Größen liest das Plugin wie Python aus dem Katalogeintrag `gewindeeinsaetze_3ddruck_ruthex`. Quelle über `common::profile_source` (Eintrag `einschraubtiefe_werkstoffgruppen` bzw. `gewindeeinsaetze_3ddruck_ruthex`).
- `common.rs`: `Hole` trägt jetzt `is_blind` (Endfläche des Features, Senkungs- und Gegenbohrungsboden zählen nicht) und `thread` (Gewindezuordnung wie in `_extract_holes`, Überlappung zuerst); `truthy` ist Pythons Wahrheitswert für JSON.
- **`model.threads`:** Seit SolidCraft 0.62 ist der Befehl `read_only` und für eine `read`-Entry erlaubt (unter 0.50 bis 0.60 verweigert, Ticket 6174). Das Plugin fragt ihn jetzt ab (`runtime.commands`), die Zuordnung der Gewinde zu den Löchern und die Einordnung von Gewindelöchern gleichen damit Python (das Tor bestätigt es am Gegentest `gewinde`: ein Gewinde mit `thread_depth` 12 mm im 14 mm tiefen Loch gibt 12 mm). Ein Host unter 0.62 würde den Befehl verweigern und damit den ganzen Lauf beenden (SolidCraft hält nach einer Verweigerung einen Fehlerzustand); `min_host_version` 0.66.0 schließt das aus. Getestet ist nur die gepinnte Version 0.67.0.
- **Werkstoff (#372):** Wie in Python bestimmt der Werkstoff den Faktor und hängt „in <Werkstoff>“ (bei ungeprüften Werten „, unverified value“) an die Meldung. Reihenfolge wie `design_rules.check`: Parameter `material` (Entries `thread-depth`, `all-rules` und seit #47 `hole-edge-distance` und `min-wall-thickness`: im Profil `cnc_alu` 1,2 d für glatte Durchgangslöcher in Stahl, 1,5 mm Wand in Kunststoff, `common::Profile::apply_material`), sonst `rules.material` in den Metadaten des Teils (`save_rules`, Schlüssel `dev.mechvane`, älterer Schlüssel `io.github.nilsgollub.inventa`; gelesen über `component.metadata` mit Komponente 0, denn `document.metadata` ist für ein `read`-Entry verweigert), sonst der eine den Körpern zugewiesene Werkstoff (`inspect.measure`; „Default“ und Werkstoffe außerhalb der Tabelle zählen nicht). Ein Werkstoff ohne Einschraubwert als Parameter oder gespeichert (Kupfer, PLA) lässt die Gewinde ungeprüft: eine Warnung „not checked“ je Gewinde, bei Kunststoffen mit dem Hinweis auf Einsätze, alle anderen Regeln laufen (#391). Werkstofftabelle, Aliase und ISO-Kernlochtabelle stehen **einmal** in `mechvane/data/thread_engagement.json`; Python (`hole_tables.py`, `design_rules.py`) liest sie, das Plugin bettet sie mit `include_str!` ein. Neue Befehle in `runtime.commands`: `component.metadata`, `inspect.measure` (ändert die Freigabe-Prüfsumme des Plugins).
- **Grenzen:** Tiefenausdrücke jenseits von „<Zahl> mm“ wie bei den anderen Regeln.
- Tor: Gegentest `tests/gewinde.build.json` (zwei Gewindelöcher, Kernloch, zwei Sacklöcher ohne Gewinde, drei Einsatzlöcher mit zu kleinem Vorloch und zu geringer Tiefe, Durchgangsloch und Gegenbohrung als Ausnahmen); die Referenzteile lösen beide Regeln nicht aus, `MUST` schreibt die Zahlen vor (7 Befunde `thread_depth` in beiden Profilen, 3 `heat_set_insert` in fdm, 0 in cnc); `material_runs` im Tor: Parameter (alu, brass, steel, „ALU wrought“), gespeichert (neuer und älterer Schlüssel, Parameter schlägt gespeichert), den Körpern zugewiesen (Steel), Werkstoff ohne Wert als „not checked“ (#391), jeweils gegen `design_rules.check` und mit „in <Werkstoff>“ in der Meldung.

## U3-Abschluss: Urteil, gespeichertes Profil, Katalog, Abweichungen (#221)

- **Nicht geprüft (#477):** `all-rules` (und die Einzel-Entries `hole-edge-distance`, `min-wall-thickness` für ihre Regel) gibt `not_checked` mit denselben Texten wie `design_rules.check` zurück, nur wenn es etwas zu nennen gibt (`src/not_checked.rs`); das Findings-Panel zeigt sie nicht.
- **Gesamturteil:** `all-rules` gibt neben den Regeln `status`/`verdict` (`ok`, `warn`, `fail`), `profile` und `summary` zurück, wörtlich wie `design_rules.check` (Regelreihenfolge und Wortlaut, ein Teil ohne feste Körper ist `warn`), und je Regel `ok_count`. Das Panel liest nur die Regeln (die Schlüssel kommen nach dem Panel dazu). Anders als Python **behält das Plugin die `ok`-Befunde in der Liste** (kein `verbose`-Filter; `ok_count` zählt sie trotzdem), das Tor vergleicht mit `verbose=True`. Das Tor prüft `verdict`, `status`, `profile`, `summary` und `ok_count` für beide Profile und alle Teile gegen Python.
- **Gespeichertes Profil:** Reihenfolge wie `design_rules.check`: Parameter `profile`, sonst `rules.profile` der Teilmetadaten (`component.metadata`, derselbe Weg wie beim Werkstoff, `dev.mechvane` oder der ältere Schlüssel), sonst der Standard des Entries (`fdm_0.4`, bei den CNC-Regeln `cnc_alu`). Die Profilfelder in `plugin.json` tragen dafür **keinen `default`** mehr: Der Dialog der App schickt einen vorgewählten Wert immer mit und hätte das gespeicherte Profil überstimmt (Befund des Opus-Reviews, PR #376); leer lassen heißt gespeichert, sonst Standard. Das Tor setzt ein Profil über `document.metadata.set` (`saved_profile_runs` am Teil `flaechenregeln`, dessen Befunde je Profil verschieden sind): ganzes Ergebnis gegen `design_rules.check` für beide Richtungen, Parameter-Vorrang, ein Einzel-Entry mit eigenem Standard (`undercut`) und ein unbekanntes gespeichertes Profil (wird abgelehnt). Ein gespeichertes Profil als Wörterbuch ignoriert das Plugin (heute schreibt `save_rules` nur Namen). Ein unbekanntes gespeichertes Profil lehnt der Lauf ab.
- **Katalog eingebettet statt zur Laufzeit gelesen:** Das Plugin hat als `read`-Entry keinen Dateizugriff, eine Berechtigung dafür wäre eine zusätzliche Freigabe und ein Pfad, der auf Installationen ohne `katalog/` fehlt (ein pip-Paket hat ihn nicht). Die Einträge, die eine Regel zitiert (rund 3 KB je Eintrag), und die Tabellen (`design_profiles.json`, `thread_engagement.json`) stehen deshalb einmal im Repo und gehen per `include_str!` in die Binärdatei; Python liest dieselben Dateien. Preis: Eine Änderung an Katalogeintrag oder Tabelle braucht einen neuen Plugin-Bau (der Workflow läuft bei Änderung dieser Dateien), alte installierte Plugins zeigen bis zum Update den alten Wortlaut.
- **In Python bleiben** (kein Regelverlust, alle zehn Regeln laufen im Plugin): `save_rules` (schreibt Teilmetadaten und speichert, ein `read`-Entry darf das nicht; Werkzeug `check_design` bzw. `mechvane check` bleibt der Weg), eigene Profile als Wörterbuch (`profile` als Objekt; das Plugin kennt die Namen `fdm_0.4`, `cnc_alu`), `verbose=False` mit gekürzten Listen, die Felder `material` und `material_source` des Ergebnisses und die Auswertung durch die Agentenwerkzeuge (`check_design`, Verschraubung). Das Plugin wählt den Werkstoff wie Python, gibt ihn aber nicht aus.
- **Abweichungsliste (Stand 2026-12-19):** Probe ohne Schnitt statt Kugelschnitt (`inspect.classify_points`); Tiefenausdrücke nur als Zahl oder „<Zahl> mm“; parametrischer Radius einer kopierten Verrundung ohne Fläche gilt als unbekannt; Hosts unter 0.66 werden nicht unterstützt (`model.threads`); `ok`-Befunde bleiben in der Liste; `material`/`material_source` fehlen im Ergebnis; der Werkstoff aus einem gespeicherten Profil-Wörterbuch kann nicht übergeben werden.

## Befund-Panel (#345)

`all-rules` füllt als Nebenwirkung ein angedocktes Panel „Mechvane findings“ (`ui@0.1`, Welt `panel-plugin`, `ui_version: 1`, Tabelle mit
`select: single`). Je Befund eine Zeile: Status (`FAIL`/`OK`/`WARN` als Text, Farben gibt es in 0.66 nicht), Regel, Fläche/Kante/Körper,
Ist, Schwelle, Meldung, Quelle (Katalogeintrag) und Zitat; Fehler zuerst. Ein Klick ruft den Entry `select-finding` (Wirkung `edit`,
`host_ui: false`): `select.set` mit Körper und Index der Fläche/Kante (Körper bei der Körper-Wandstärke) und danach `view.fit`. Das legt
weder einen Undo-Schritt an noch ändert es das Design (gemessen: Undo-Zähler unverändert). Die Zeilen-ID ist `<n>:<Ziel als JSON>`, weil
das Plugin pro Klick neu startet und es kein `ui.get-data` gibt.

- **Ausgabe für Agenten unverändert:** `all-rules` gibt dasselbe JSON zurück (einzige Ausnahme: `source` bei `cnc_alu` und `min_wall_thickness`, siehe unten); die `ui.*`-Aufrufe sind best effort (Fehler werden ignoriert, ein
  Lauf ohne Fenster funktioniert wie bisher). Das Tor (`gate.py`) vergleicht weiter gegen `design_rules.check`.
- **WIT:** `wit/plugin.wit` stammt vom Tag v0.66.0 und bleibt bewusst darauf: v0.67.0 fügt nur `ui-v2` und weitere Worlds hinzu, nichts Benutztes ändert sich; `plugin.check` und `gate.py` laufen gegen 0.67, 0.68, 0.69.1, 0.73.0 und 0.80.0 grün (WIT in v0.68.0, v0.69.1 und v0.73.0 unverändert) (gegenüber dem früheren 0.50-WIT neu: `screen@0.1` und `control.usage`, beides additiv und vom Plugin nicht benutzt; die Recherche vom
  2026-12-14 hielt 0.63 bis 0.66 irrtümlich für bytegleich, es gilt bis 0.65).
- **Quelle je Profil:** `design_profiles.json` kann je Profil und Regel eine andere Quelle desselben Katalogeintrags wählen (`source_select`:
  `url`, `titel_contains`). Für `cnc_alu` zeigt `min_wall_thickness` damit Protolabs-Zitat und den CNC-Satz der Aussage statt des FDM-Textes;
  `fdm_0.4` bleibt unverändert. Python (`design_rules._profile_source`) und Plugin (`common::profile_source`) tun dasselbe.
- **Grenzen in 0.66:** keine 3D-Überlagerung oder Einfärbung der Befunde, keine farbigen Badges, keine Links, keine Zwischenablage;
  `select.set` und `view.fit` sind `edit`, deshalb ein eigener Entry.
- **Grenzen des Panels:** Das Panel zeigt höchstens 300 Zeilen (Fehler zuerst, danach eine Hinweiszeile „N more findings not shown“), Meldung und
  Zitat sind auf 300 Zeichen gekürzt; sonst überschreitet ein großes Teil die 1-MiB-Grenze je Panel und das Panel bliebe leer. Das JSON hat alles, über 1 MiB von den bestandenen Befunden nur die Zahl.
  Ein Klick auf eine veraltete Zeile (Teil seit der Prüfung geändert) wählt nichts, wenn Name und Index der Fläche nicht mehr zusammenpassen, und meldet „run it again“.
  Rust-Tests (`cargo test`, auf dem Host) decken Zahlentext, Kürzen, Zeile-zu-Auswahl und Bounding Box ab; die Körperwahl bei gleichen Namen, die Panelgröße nahe 1 MiB und der Klick im Fenster für Mehrkörperteile sind nicht getestet.

## Icons und Gruppen (#362)

Jeder Ribbon-Eintrag trägt ein eigenes Icon (`x-solidcraft-icon` am `input_schema`), die Prüfungen sind in drei Gruppen
hinter je einem Knopf mit Auswahlmenü zusammengefasst (`runtime.ribbon_groups`, SolidCraft 0.66):
**Holes** (hole-edge-distance, hole-depth-ratio, horizontal-hole, countersink-clearance), **Walls**
(min-wall-thickness, pocket-corner-radius), **Make** (printability, undercut). `all-rules` bleibt ein eigener Knopf,
`select-finding` hat keinen (`host_ui: false`).

- Die SVGs in `mechvane-checks/icons/` erzeugt `make_icons.py` (`python3 plugins/checks/make_icons.py`; `--check` prüft nur).
  Format nach `docs/plugins.md` von SolidCraft: `viewBox 0 0 64 64`, absolute Pfade `M L C Q A Z`, nur Farben der Icon-Palette
  (`#34465b` Umriss, `#e2e8ef`/`#b8c3cf`/`#8e9faf` passive Flächen, `#328bd3`/`#236ead`/`#b9ddf8` Akzent), kein Text, keine
  Transformationen. Stil wie die Modell-Icons von SolidCraft: grauer Körper, das Gemessene in Blau.
- `build.sh` packt `icons/*.svg` ins ZIP. `gate.py` ruft `plugin.check` und wertet jedes Problem (SolidCraft meldet ein
  abgelehntes Icon nur als `warning`, der Eintrag fällt still auf das Steckersymbol zurück) als Fehler.
- Icons gehören nicht zum Approval-Hash: eine Änderung erfordert keine neue Freigabe.
- **Biegungen und Profillöcher (#391):** Biegeflächen eines Blechs (`:bend.`) sind weder Loch noch Langlochende. Ein Loch ist nur dann ein Sackloch, wenn das Feature eine Fläche innerhalb des Lochs hat; ein Loch im Profil der Platte geht durch. Gegentest `tests/blech.build.json`.
- **Locherkennung (#476):** Ein Gewinde macht nur den Zylinder zum Loch, der seinen Kernradius und seine Höhe hat (Wellenmantel nicht). Eine Senkung, die tiefer ist als das Blech, zählt als Loch mit dem Durchmesser des Features und gibt eine Warnung (`Hole::narrow`). Stufen aus getrennten Schnitten oder STEP zählen nur dann wie `:cbore:`, wenn beide Durchmesser und die Tiefe zu Durchgangsloch und Kopfsenkung passen (`head_recess` in `thread_engagement.json`) und weder Gewinde noch Einsatz im Spiel ist; sonst werden sie voll geprüft. Zollgewinde nehmen ihren Außendurchmesser, bei Werkstoffen nur mit `any_thread`; Rohr- und andere Gewinde heißen „not checked“. Weitere Abweichung von Python: Ist der Bohrungsdurchmesser einer zu tiefen Senkung ein Ausdruck (`Hole::unread`), kennt ihn das Plugin nicht. Es warnt trotzdem; reicht der Randabstand nicht für den Durchmesser am engen Ende, meldet es „not checked“ (Gegenprobe `countersink_expression_runs` in `gate.py`). Prüfteil `tests/locherkennung.build.json`.
- **Gegenläufige Sacklöcher (#496):** `split_at_material` (`common.rs`, Vorlage `geometry.split_at_material`) trennt koaxiale Zylinderstücke, zwischen denen rundum Material liegt (vier Ringpunkte bei 0,99 r, `inspect.classify_points`). Damit das Budget von 256 Befehlen reicht, fragt es zuerst einen Punkt je Stelle und die übrigen nur dort, wo dieser im Material liegt; Lücken in einer weiteren Bohrung fragt es gar nicht. Lehnt SolidCraft ab, warnen `thread_depth` und `heat_set_insert`. Prüfteil `tests/gegenloch.build.json`.
- **Liegende Rundungen (#501):** Schneidet eine ebene Fläche die Rundung vor ihrer breitesten Stelle ab, zählt die Höhe dieses Schnitts am Loch, auch bei schrägem Schnitt (Schnittpunkt aus der quadratischen Gleichung, längs und quer zur Rundung); `inspect.classify_points` entscheidet auf beiden Seiten des Schnitts. Der Bogenwinkel taugt dafür nicht: SolidCrafts Flächenschwerpunkt liegt bei manchen Schnitten um 0,3 % daneben, der Winkel wird dadurch gut 20 % zu groß. Nicht gemessen: Schnitte durch gewölbte Flächen. Prüfteil `tests/halbstab.build.json` (halbrunder Stab Ø 16, 3 mm hoch, Senkung Ø 13,2: Wand 0,82 mm).
