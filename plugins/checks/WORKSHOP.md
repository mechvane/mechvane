# Mechvane: Design checks

Check a part before you print or mill it. One click runs ten design rules on the open SolidCraft design and lists what it finds: what was measured, what the limit is, and which source the limit comes from, with the quoted passage.

![Design checks in SolidCraft](mechvane-checks-cover.png)

## What it checks

- **Holes:** edge distance, depth, holes that lie flat in a print, room for countersinks
- **Walls:** the thinnest wall around every hole, between holes and beside keyways, and the corner radius of pockets
- **Threads:** engagement depth by material, and the pilot hole of heat-set inserts
- **Making it:** overhangs and small holes for 3D printing, undercuts for 3-axis milling

There are two profiles: FDM printing with a 0.4 mm nozzle, and CNC milling in aluminium.

## How to use it

1. Open your part and go to the **Model** tab, group **Plugins**.
2. Choose **all-rules**, pick a profile and run it. Single rules are under **Holes**, **Walls** and **Make**.
3. The findings open in a table, failures first. Click a row to jump to the face.

Your AI agent can run the same checks as a tool and gets the same numbers.

## Good to know

- The plugin only reads your design. It has no network and no file access.
- A finding is a hint for your own judgement, not a strength calculation. Shapes it cannot measure are listed as not checked in the JSON result of all-rules; the table does not show them. A few rare shapes can still be missed, see the known limits in the changelog.
- Needs SolidCraft 0.69 or newer; tested with 0.73.

## Part of Mechvane

Mechvane is the open mechanical engineering layer for SolidCraft: bolted connections, joints that survive part changes, collision and tolerance checks for assemblies, keyways and a knowledge catalog with sources, for you and your agent. The full package is free: [mechvane.dev](https://mechvane.dev/) and [github.com/mechvane/mechvane](https://github.com/mechvane/mechvane).
