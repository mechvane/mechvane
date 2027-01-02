# Plugins `mechvane-knowledge` und `mechvane-knowledge-own` (#591, #594)

Der Wissenskatalog als SolidCraft-Plugin, vor allem für den eingebauten Assistenten. Von Hand gehen im Menü „Inspect“ nur `search` und
`entry`; für `lookup` fehlt dem Formular von SolidCraft ein Feld für die Schlüssel. Es steht deshalb nicht in der Oberfläche (`host_ui`), nur als Werkzeug. Die Knöpfe liegen unter **Model > Plugins > Catalog** (zweites Paket: **Catalog+**) und im Reiter **Inspect**. Ab SolidCraft 0.70. Es liest nur: keine Host-Befehle, kein Netz,
von Dateien nur die Ablage eigener Quellen, wenn der Nutzer sie freigibt (#594). Im Paket stecken alle Einträge aus `katalog/eintraege/` mit freier Quelle; Buchquellen, private Einträge und Zitate lässt
`build.rs` weg. Eine zweite Pflege gibt es nicht.

## Zwei Pakete, vorerst

| Paket | Name im Fenster | Inhalt | verlangt |
|---|---|---|---|
| `mechvane-knowledge` | Mechvane: Design knowledge (public catalog) | öffentlicher Katalog | nichts; der Zugriff auf Dateien fehlt schon im Code |
| `mechvane-knowledge-own` | Mechvane: Design knowledge + your own sources | derselbe Katalog, dazu eigene Quellen und `connect` | Ordner `store`, nur lesen |

Grund: Das Installationsfenster von SolidCraft lässt „Install“ grau, bis jeder Ordner aus dem Manifest gewählt ist. Beide kommen aus demselben
Code (Merkmal `own-sources` in `Cargo.toml`), `gate.py packages` prüft, dass sie sich nur darin unterscheiden. Ein Nutzer nimmt eines von beiden; sind beide da, fragt der Assistent womöglich das ohne eigene Quellen.
**Sie werden wieder eins, sobald SolidCraft freiwillige Ordner kann** (solidcraft#35991, Plan in #601).

## Aufrufe

| Aufruf | Eingabe | Antwort | Vorbild in Python |
|---|---|---|---|
| `search` | `question`, dazu `material`, `process`, `area`, `limit` | Treffer mit Aussage, Werten, Geltungsbereich und Quelle; `missing` nennt Wörter der Frage, die ein Treffer nicht enthält | `knowledge_search` |
| `entry` | `id` eines Treffers | der ganze Eintrag mit allen Werten, Ausnahmen, Quellen und verwandten oder widersprechenden Einträgen | `knowledge_entry` |
| `lookup` | `table` + `keys` (+ `columns`) oder `material` (+ `property`) | eine Zeile einer Normtabelle oder ein Werkstoffkennwert; fehlt die Größe, kein Wert, sondern die Nachbarn | `knowledge_lookup` |
| `connect` | `off` zum Abschalten | schaltet die eigenen Quellen ein | nur in `mechvane-knowledge-own`; Python nimmt `MECHVANE_SOURCES` |

## Eigene Quellen (#594)

Anleitung für Nutzer: `docs/own-sources.md`. `mechvane sources check` schreibt die Ablage, `src/own.rs` liest sie, `mechvane/sources.py` (`load`)
prüft dasselbe. Die Einträge kommen hinter den öffentlichen Katalog, der Index wird beim Aufruf ergänzt (`Index::extend`), nur für `search`.

- **Warum `connect`:** Liest ein Plugin einen Ordner ohne Freigabe, beendet SolidCraft den ganzen Lauf, das Plugin kann es nicht abfangen.
  `connect` liest einmal und setzt dann den Merker `own_sources` in den Plugin-Einstellungen; ohne Merker wird der Ordner nie geöffnet.
- Wird die Freigabe danach entzogen, scheitern die Aufrufe mit dem Namen des Ordners; `sources: public` und `connect` mit `off` gehen weiter.
- Ablage: Übersicht `mechvane-sources.json` und Teile unter 900 kB, weil SolidCraft je Datei höchstens 1 MiB liest. Zusammen 4 MB:
  gemessen mit 3,7 MB und 44 000 Zeilen 2,7 Mrd. Fuel (Grenze 5), 46 MiB (96), 0,3 s.

**Kurzanleitung** für „Custom instructions“: “Before you fix a dimension that comes from a standard, a catalogue or a design rule, look it up with
the mechvane-knowledge tools (lookup for a standard's size, search for rules) and use its values. Do not guess such values.”
(Mit eigenen Quellen: “the mechvane-knowledge-own tools”.)
Im Fenstertest #590 rief der Assistent das Probe-Plugin mit einer solchen Anleitung in 4 von 4 Läufen auf, ohne in 5 von 8.

Der Assistent sollte den Auftrag direkt bekommen („Nut für O-Ring 20 × 2, Maße aus dem Katalog“). „Connect“ in den Einstellungen ist dafür nicht
nötig und meldet in SolidCraft 0.79 fälschlich „No“ (solidcraft#46392).

## Bauen und prüfen

```sh
plugins/knowledge/build.sh                      # wasm32-unknown-unknown -> Komponente -> ZIP
(cd plugins/knowledge && cargo test --features own-sources)
python3 plugins/knowledge/gate.py               # alles, etwa eine Minute; einzelne Teile als Argument
```

Das Tor stellt Python und Plugin dieselben Fragen und vergleicht die ganzen Antworten: Nachschlagen aus dem Katalog selbst erzeugt, Suche mit
den Fragen aus `tests/knowledge/`, jeden Eintrag einmal. Danach beantwortet das gebaute Paket einige davon in SolidCraft, aus dem Ordner und
installiert als Werkzeug (Wegwerfprofil); nur der zweite Weg prüft das Eingabeschema. `packages` vergleicht die zwei Pakete. `own` und `own-solidcraft` tun dasselbe mit einer
erfundenen Ablage und gehen jeden Zustand der Freigabe durch. Wer
`katalog_suche.py` oder `katalog_lookup.py` ändert, zieht das Plugin nach; die Wortlisten in `src/words.rs` vergleicht das Tor ebenfalls.
Anders sind die Sätze, die ein Werkzeug des MCP-Servers nennen (`PHRASES` in `gate.py`), die ähnlichen Einträge bei unbekannter `id`, die
fehlenden Zitate und die Grenze von 60 Wörtern je Frage.

## Aufbau

- `src/index.rs`, `src/text.rs`: Wörter und Suchindex. `build.rs` rechnet den Index beim Bauen, darum kostet eine Frage wenig.
- `src/search.rs`, `src/answer.rs`: Rangfolge und Antworten. `src/lookup.rs`: Nachschlagen. `src/py.rs`: Zahlen und Texte wie in Python geschrieben.
- `regex-lite` kennt kein Unicode und kein Lookaround; `ascii_words` und `size_ranges` gleichen das aus.

## Stand 2027-01-01 (414 Einträge)

Komponente 4,4 MB (Grenze 16), ZIP 1,1 MB. Je Aufruf 240 bis 510 Mio. Fuel (Manifest: 5 Mrd.), 14 MiB (48), 30 bis 60 ms. Größte
Antwort 12,6 kB; der eingebaute Assistent kürzt ab 20 kB, das Tor prüft das. Messungen der Machbarkeitsprobe: #522.

Beide Pakete hängen ab 0.4.0 an jedem Release.
