# Your own sources in the knowledge catalog

Mechvane's catalog holds values with a free, public source. Works standards, tables you typed out of a book and rules your team
learned the hard way can stand next to it: you put them into one folder, Mechvane checks them, and the search, the lookup and the
assistant answer from both. Every answer from your folder is marked `privat` and names the work, the edition and the place.

## In five minutes

```sh
pip install "mechvane[excel]"            # without [excel] for CSV only
mechvane sources init  my-sources        # a folder with examples
mechvane sources check my-sources        # says for every file: accepted, refused (and why) or not listed
```

Replace the examples (their numbers are invented), list your files in `sources.json`, run `check` again.

**In SolidCraft** install the plugin *Mechvane: Design knowledge + your own sources*. When it asks for `store`, choose the folder
`my-sources/store`, not the folder around it. Then run *Use my own sources* (`connect`; tab **Model**, **Catalog+**) once, yourself or through the assistant. Without
`connect` the plugin never opens the folder.

| Plugin | Holds | Asks for |
|---|---|---|
| *Mechvane: Design knowledge (public catalog)* | the public catalog | nothing |
| *Mechvane: Design knowledge + your own sources* | the same catalog and your sources | your folder `store`, for reading |

Install only one of them. With both, the assistant may ask the public one, which does not know your sources and finds nothing there. There are two because SolidCraft's install window insists on
every folder a plugin may use. Once it lets you leave a folder out, they become one plugin again.

**With the MCP server**: set `MECHVANE_SOURCES` to `my-sources`.

After a change only `mechvane sources check` is needed.

## What can go in

| Form | For | Notes |
|---|---|---|
| CSV (`.csv`) | tables | UTF-8; separator `;`, `,` or tab |
| Excel (`.xlsx`) | tables | one table per sheet; needs `openpyxl` |
| Google Sheets | tables | download as `.xlsx` or CSV; a `.gsheet` file is only a link |
| Entry (`.json`) | a rule or a few values | as `entries/example.json` from `init` |

`.xls`, `.xlsm`, Word files and pictures are refused with the way out. PDF and text documents are not read yet;
searching them and reading their pages is planned for a later version.

## Tables

```csv
#title;Keepers for axles, works standard 12
#place;page 4
#alias;WS 12
#range;d
d: axle diameter [mm];a: width [mm];screw [-];note
>16..25;21;M8;
>25..40;26;M10;only with washer
```

- `#title` is the name people look it up by, `#place` where it stands in the work, `#alias` other names.
- `#key` names the columns that pick a row by an exact value, `#range` those with a size range: `>16..25` (over 16 up to 25), `16..25`
  (both included), `16..<25`, `>160`, `<=16`.
- Every column has its unit: `b [mm]` or `b: groove width [mm]`, `[-]` for none. A pair such as `11..13` is a value from–to.
- **Comma and point:** name the decimal sign of the source in `sources.json`. With `"decimal": ","` the text `1.200` is 1200 and `1,2` is 1.2;
  with `"decimal": "."` it is the other way round. Without it `1.200` alone is refused, because it can mean both. The store holds plain
  numbers, so search and lookup never have to guess, and a question may use either sign.
- A column without a unit holds numbers only if every cell is a plain one. `1.4310`, `0815` or a list such as `8.8`, `A2-70` stays
  text, exactly as written. In Excel format such cells as text, or it drops the last zero itself.

Nothing is guessed. A missing unit, a date (Excel turns `1.2` into one), a percentage, merged or hidden cells, a formula without a
result, raised characters (a footnote behind a number), a number format that shows something else than the stored value, a row with more
fields than column names and overlapping ranges are refused, with the cell or row.

## sources.json

```json
{"sources": [{"file": "tables/keepers.csv", "title": "Works standard 12", "edition": "2026-03", "decimal": ",", "model_may_read": true}]}
```

A file that is not listed is never read, nor one without `"model_may_read": true`. That line is your decision, work by work, that a
language model may read it: some publishers forbid that, so check the licence first.

## Where your data goes

- `check` works on your computer only. The folder `store` it writes holds the values, without quotes and paths. The id of a table is made from its
  file name (`tables/keepers.csv` is `own_keepers`) and stands in the answers.
- The plugin has no network access and reads only the folder you allowed. Mechvane publishes nothing.
- **An assistant sends what it finds to its model provider**, like everything else it reads. The switch `sources: public` leaves your
  sources out of one call, `connect` with `off` turns them off.

## Limits and messages

Together 4 MB (roughly 40,000 table rows), 5,000 rows per table. Of a long table `entry` shows the start, `lookup` finds
every row. `own_sources` in an answer says why your sources were not used: no
store in the folder, a damaged one, or one made by another version. All three are solved by `mechvane sources check`. If you take
back the folder's permission while connected, calls fail until you allow it again or run `connect` with `off`. Material tables of
your own are found by `search`; `lookup` with `material` knows the public alloys.
