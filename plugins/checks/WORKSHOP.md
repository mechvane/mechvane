# Mechvane: Design checks

**For you and your agent, on the same model.** Check a part before it is printed or milled: you with one click, your agent with one tool call. Both run the same checks and get the same findings.

One run applies ten design rules to the open SolidCraft design and lists what it finds: what was measured, what the limit is, and which source the limit comes from, with the quoted passage.

![Design checks in SolidCraft](mechvane-checks-cover.png)

## What it helps you catch

- A screw hole so close to the edge that the material around it can tear out
- A thin web between two holes, or between a hole and a pocket, a slanted face or a keyway
- A thread that is long enough in steel but too short in aluminium
- An overhang that needs support in the direction you want to print
- A sharp pocket corner that no end mill can cut

## The ten rules

| Rule | What it looks at | Limit |
|---|---|---|
| **Edge distance** | hole centre to the nearest edge | 1.5 × hole diameter; 1.2 × for smooth through holes in steel (CNC profile) |
| **Wall thickness** | walls around and between holes, walls without holes, the size of the body | 1.2 mm printed; 1.0 mm milled, 1.5 mm in plastic |
| **Thread depth** | engagement of tapped holes, by material | 1 × thread diameter in steel, 1.4 × in wrought and 2 × in soft aluminium, 1.5 × in brass |
| **Heat-set inserts** | diameter and depth of the hole, M2 to M8 | ruthex data for each size |
| **Horizontal holes** | holes that lie flat in a print and sag at the top | above 6 mm diameter (our own limit) |
| **Printability** | overhangs on flat and curved faces, very small holes | 45°, 2 mm diameter |
| **Hole depth** | deep, narrow holes in milled parts | 10 × diameter |
| **Pocket corners** | inside corners a round cutter has to reach | 1.5 mm radius (our own limit, a 3 mm end mill) |
| **Undercuts** | faces a 3-axis mill cannot reach from above | any such face |
| **Countersinks** | countersinks that cut a neighbouring wall or go through the whole sheet | any such place |

The limits come from sources you can open and read yourself, such as the Hubs and Protolabs design guides, the Bossard table for thread engagement, EN 1993-1-8 for edge distances and the ruthex insert data. Each finding names its source. Where a value is only a rule of thumb without a checked source, the finding says so.

## Two profiles

- **`fdm_0.4`:** FDM printing with a 0.4 mm nozzle. Adds overhangs, horizontal holes and heat-set inserts.
- **`cnc_alu`:** 3-axis CNC milling, set up for aluminium. Adds pocket corners, hole depth and undercuts.

Edge distance, wall thickness, thread depth and countersinks are checked in both. You can also set the **build direction** and the **material**. If you leave the material empty, the plugin takes the one assigned to the part in SolidCraft.

## In the window

1. Open your part and go to the **Model** tab, group **Plugins**.
2. Choose **all-rules**, pick a profile and run it. Single rules are under **Holes**, **Walls** and **Make**.
3. The findings open in a table, failures first. Each row shows the measured value, the limit, a short explanation and the source.
4. Click a row to select the face and zoom to it.
5. Change the part and run the check again.

**Tip for heat-set inserts:** put `insert` in the name of the hole feature, for example "M3 insert". The plugin then checks it as an insert hole and not as a plain blind hole.

## With your AI agent

Every rule is also a tool for SolidCraft's assistant and other AI agents. Your agent gets the same numbers as you, with position, limit and source for every finding.

- **It checks its own work:** build a part, run the check, fix what fails, check again.
- **It tells you why:** every limit comes with its source, so you can follow the decision.
- **It hands over cleanly:** you run the same check on the same model and see the same findings.

Try: *Check this part for CNC milling, fix what fails and show me what you changed.*

## Good to know

- The plugin only reads your design. It has no network and no file access.
- **FAIL** means a limit is broken. **WARN** means: take a look, it may be fine for your part.
- A finding is a hint for your own judgement, not a strength calculation.
- Shapes it cannot measure are listed as not checked in the JSON result of all-rules; the table does not show them. A few rare shapes can still be missed, see the known limits in the [changelog](https://github.com/mechvane/mechvane/blob/main/CHANGELOG.md).
- Needs SolidCraft 0.69 or newer.

Found a part that is judged wrongly? Please open an [issue](https://github.com/mechvane/mechvane/issues), ideally with the design attached. Such parts make the rules better for everyone.

## Part of Mechvane

Mechvane is the open mechanical engineering layer for SolidCraft: bolted connections, joints that survive part changes, collision and tolerance checks for assemblies, keyways and a knowledge catalog with sources, for you and your agent. The full package is free: [mechvane.dev](https://mechvane.dev/) and [github.com/mechvane/mechvane](https://github.com/mechvane/mechvane).

To put the screws in as well, try the companion plugin [Mechvane: Bolted connection](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-bolted).
