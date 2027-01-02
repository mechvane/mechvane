<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/mechvane/mechvane/main/docs/media/logo-wordmark-dark.png">
  <img alt="Mechvane" src="https://raw.githubusercontent.com/mechvane/mechvane/main/docs/media/logo-wordmark-light.png" width="320">
</picture>

# Mechvane

**You and your agent on the same model.**

**[Website](https://mechvane.dev/)** · **[Roadmap](https://mechvane.dev/roadmap/)** · [PyPI](https://pypi.org/project/mechvane/)

> **New in 0.3:** Assemblies on SolidCraft get their checks. Mechvane finds parts that run into each other, also while a joint moves, calculates tolerance chains over the joints, cuts keyways and ring grooves to the standard and keeps shared dimensions in step across files. The design checks measure many more shapes as they are and say what they could not check. Both plugins for SolidCraft's own app come along.

The mechanical engineering layer for [SolidCraft](https://github.com/tangency-labs/solidcraft), for
individual engineers, makers and small and medium-sized companies: design checks with cited sources,
bolted connections, standard parts and assemblies whose joints stay where you put them. Model by hand
in SolidCraft, hand a step to an AI agent, or both: you work on the same parts and get the same
design checks either way. The core stays small; domain modules (sheet metal, frames, drawings …) load
only when a document or the user needs them.

![A joint jumps to the wrong bore after a part edit, update_links puts it back](https://raw.githubusercontent.com/mechvane/mechvane/main/docs/media/update_links.gif)

*Change a part, and `update_links` notices that a joint jumped to a different bore and
repairs it (regenerate with `python3 tools/demo_update_links.py`).*

## Guiding principles

- **One model, many hands.** Every action is a typed command. You in the GUI, your scripts,
  plugins and AI agents (MCP) share one interface, with undo, batch rollback and precise
  error messages, so you can pick up where your agent left off and the other way round.
- **Engineering knowledge for you and your agent.** An open, sourced knowledge catalog: standard
  values from freely accessible sources, best practice from public handbooks and design
  guides, our own measurement series on the printer. Every rule carries its source,
  rationale, exceptions and severity (error or hint), so `check_design` does not guess and
  an agent proposes what an experienced engineer would.
- **No dead weight.** What monolithic CAD suites carry around (piping, cable harness, BIM,
  rendering studio …) is a plugin here or left out.
- **Proven workflows where they work.** Design accelerators (bolted connections, shafts,
  gears), frame generator, standard parts, ISO drawings with parts list, rule-based
  configuration.
- **Text- and git-friendly file format.**

## Foundation

Mechvane builds on [SolidCraft](https://github.com/tangency-labs/solidcraft) (Rust,
Apache-2.0), an open CAD kernel and app where "everything is a command", with a built-in
MCP server. SolidCraft stays unchanged as a dependency; Mechvane adds its own layer on top
([ADR 0001](https://github.com/mechvane/mechvane/blob/main/docs/adr/0001-grundlage-solidcraft.md)).

## Plugins for SolidCraft

These plugins bring Mechvane into SolidCraft's own app, for you and your agent alike: what you start from the ribbon, your agent calls as a tool, on the same model. Get them from the SolidCraft Workshop:

- **[Design checks](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-checks):** ten design rules for printed and milled parts; every finding names its source.
- **[Bolted connection](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-bolted):** drills the parts, picks the screw length and seats screw, washers and nut.
- **[Design knowledge](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-knowledge):** sourced rules, standards' dimensions and material values. Needs no folder.
- **[Design knowledge + your own sources](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-knowledge-own):** the same catalog plus [your own tables and rules](https://github.com/mechvane/mechvane/blob/main/docs/own-sources.md) from a folder you choose; the free Python package `mechvane` prepares that folder. Take this one or the one above, not both.

## Quick start

Requirements: Python ≥ 3.11. Everything else comes with `mechvane setup`: it downloads the
pinned `solidcraft-cli` (v0.80.0) from the
[SolidCraft release](https://github.com/tangency-labs/solidcraft/releases) for your platform
(Linux x86_64/aarch64, Windows x64/arm64, macOS) and checks its SHA256. No build needed;
rendering works headless too.

```sh
pip install mechvane
mechvane setup        # SolidCraft CLI, a download of about 190 to 230 MB, once
mechvane mcp          # MCP server for your agent (see below)
```

Everything runs locally and offline after `mechvane setup`. You model by hand in SolidCraft's own app;
Mechvane connects to the window you have open.

Tested on Linux and Windows 11 (x64). On macOS, installation and a short test run in CI; the full test set
passed on Apple silicon but for one point ([#8](https://github.com/mechvane/mechvane/issues/8)).
Where `pip` refuses to install outside a virtual environment (Homebrew's Python on a Mac, newer Linux
distributions), create one first: `python3 -m venv .venv && source .venv/bin/activate`.
If `mechvane` is not found after a user install on Windows, use `python -m mechvane setup` (and
`mcp`, `check`) instead.

An existing `solidcraft-cli` is used when you set `SOLIDCRAFT_CLI` or skip `mechvane setup`
and have it on your `PATH`.

As an MCP server for an agent (e.g. Claude Code), `.mcp.json` in your project:

```json
{
  "mcpServers": {
    "mechvane": {
      "command": "mechvane",
      "args": ["mcp", "--workspace", "./workspace"]
    }
  }
}
```

To work in the SolidCraft window you have open, switch on **Settings > Assistant > Agents through MCP > Let AI agents connect** in
SolidCraft (or start the app with `--control PORT`) and ask your agent to `connect_window`. It reads and builds in your window,
and you save in the app as usual. From the terminal, `mechvane check` runs the design checks on the design in that window
(or on a file: `mechvane check part.solidcraft --profile cnc_alu`), every finding with its rule, value and source.

For development, clone the repo and run the checks:

```sh
git clone https://github.com/mechvane/mechvane && cd mechvane
pip install -e .
python3 tests/mechvane/check.py      # over 600 checks, a few minutes
python3 tests/reference/check.py     # reference parts with expected values
```

Then ask, for example: "Build an 80×40×8 plate with four M5 clearance holes, bolt it to a
bracket and check the design." The agent uses `new_part`, `run` (or `run_script` for a whole build as one checked script), `bolted_connection`,
`add_joint` and `check_design`. When a part changes, `update_links` finds joints that
jumped to a different face and repairs them.
Step by step for Windows and Linux: [docs/installation.md](https://github.com/mechvane/mechvane/blob/main/docs/installation.md) (German).

## Status

Version 0.4: Mechvane runs as a Python layer on top of SolidCraft and as an MCP server for your agent, and it connects to the
SolidCraft app you have open (see the note at the top and the [roadmap](https://mechvane.dev/roadmap/)).

- **Parts and assemblies** as separate files, joints across files that `update_links` checks and repairs.
- **Your open SolidCraft window:** your agent and you work on the same design, and `mechvane check` runs the design checks there.
- **Standard parts** (screws, nuts, washers, ball bearings) and a **bolted connection assistant** that creates a connection in one call and takes it back in one call.
- **Assembly checks:** parts that run into each other, at rest or while a joint moves, fits across joints and tolerance chains.
- **Shafts and shared variables:** keyways, retaining ring grooves, a shaft calculation, and one table of variables for several parts.
- **Design check** with sourced rules, ISO 286 fits and an open knowledge catalog (`knowledge_search`,
  `knowledge_lookup` for structured standard tables and material data, `knowledge_entry`); every finding shows
  its source and quoted passage.
- **Your own sources:** works standards and tables from a folder on your computer, next to the catalog and marked as private.
- **Drawing check:** `check_drawing` names the sizes a part drawing lacks or gives twice.
- **MCP server** for your agent with clear error messages, a short report after every step and
  `verify_view` to check its work against a picture.

## Contents

- [CHANGELOG.md](https://github.com/mechvane/mechvane/blob/main/CHANGELOG.md): what changed in each release
- [mechvane.dev](https://mechvane.dev/): the project website
- [Roadmap at a glance](https://mechvane.dev/roadmap/): what is available, what comes next
- [ROADMAP.md](https://github.com/mechvane/mechvane/blob/main/ROADMAP.md) and [mechvane.dev/roadmap](https://mechvane.dev/roadmap/): what works today, what comes next and what is planned
- [docs/adr/](https://github.com/mechvane/mechvane/tree/main/docs/adr): architecture decisions
- [MCP server](https://github.com/mechvane/mechvane/blob/main/docs/mechvane-mcp.md) (`mechvane/`): tools, data model, test reports
- [tests/](https://github.com/mechvane/mechvane/tree/main/tests): layer checks and reference parts
- [docs/research/](https://github.com/mechvane/mechvane/tree/main/docs/research): research notes and practice tests, dated. Notes
  marked as drafts (e.g. `-flash`, `-gemini`) are unverified unless a check note says
  otherwise.

Most project documentation is in German for now; code and comments are in English.

## License

MIT OR Apache-2.0, at your option (`LICENSE-MIT`, `LICENSE-APACHE`), like SolidCraft, so
code can move in both directions. Contributions are under the same terms. AGPL slicers
such as CuraEngine only run as separate processes and are not part of Mechvane
(`NOTICE`). See [CONTRIBUTING.md](https://github.com/mechvane/mechvane/blob/main/CONTRIBUTING.md).

Mechvane is an independent project and is not affiliated with Autodesk or any other CAD
vendor. Product names only describe workflows.
