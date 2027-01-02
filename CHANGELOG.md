# Changelog

What changed in each Mechvane release. Mechvane is in alpha: file formats and tool names may still
change between releases, and each release names the SolidCraft version it is built and tested with.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.4.0] - 2027-01-02

### Added

- Optional structured `tabelle` section in the knowledge catalog schema (`katalog/schema.json`, validated by `mechvane/katalog.py`) with exact and bounded-range key columns, typed value columns with units, and non-overlapping rows; ten catalog table entries converted without duplicating values in `werte` (`DIN 471`, `DIN 472`, `DIN 6885-1`, `ISO 8735`, `DIN 471 / DIN 6799` detaching speed, `ISO 8752 / ISO 13337 / ISO 8750`, `VDI 2230-1`, `ISO 2341`, `DIN 6799`, `DIN ISO 14`). (#523)
- Read-only MCP tool `knowledge_lookup` (`mechvane/katalog_lookup.py`) for exact table lookups by norm, keys and optional columns (prompting on missing keys, reporting labelled neighbours without interpolating or rounding on missing sizes, listing tables on ambiguous/unknown norms) and strict material property lookups by specific alloy designation or number (always reporting condition and size limits, never returning a related alloy's value or matching generic family words alone). (#523)
- `check_drawing` tells which sizes and positions a SolidCraft part drawing lacks: for every bore, thread, countersink, slot, step, chamfer and round its size with depth and count and, direction by direction, its position, plus the overall sizes. Bolt circles, centre lines and hole notes count. What it cannot judge (sloped or curved faces, imported bodies, several bodies) is listed as not checked, never passed.
- `check_drawing` also finds the same size given twice, closed chains of dimensions, and texts or dimension lines that lie on each other in a SolidCraft drawing.
- `check_drawing` warns when sizes without a tolerance of their own have no general tolerance on the sheet, and when a fit is given without a roughness for its surface, and passes on missing or doubled datums that SolidCraft finds. The new status `warn` stands for a drawing whose sizes are complete but that leaves the workshop something to ask.
- **Two new plugins for SolidCraft, Mechvane's knowledge catalog in the window:** search sourced rules and values and read a whole entry, for you and for the built-in assistant; the assistant also looks up one row of a standard's table or one property of an alloy. *Mechvane: Design knowledge (public catalog)* needs no folder and no permission. *Mechvane: Design knowledge + your own sources* has the same catalog and also reads your own tables and rules from a folder you choose. You need only one of them; they become one plugin once SolidCraft lets you leave a folder out. (#591)
- **Your own sources in the knowledge catalog:** put works standards, tables (CSV, Excel, Google Sheets as `.xlsx`) and rules into a folder, and `mechvane sources check` says for every file whether it was taken, and if not, why. The plugin *Mechvane: Design knowledge + your own sources* and the MCP server then answer from them too, marked as private and with work, edition and place. Your files stay on your computer; an assistant sends what it finds to its model provider. Searching whole documents (PDF, text) will follow. See `docs/own-sources.md`. (#594)

### Changed

- Mechvane now uses SolidCraft 0.80.0 (was 0.73.0); `mechvane setup` downloads it. (#571) Joints take its new side fields `past_chamfer` and `slot_faces`.
- **Plugin Mechvane: Bolted connection:** with this SolidCraft version many bolts in one call take about twice as long, because SolidCraft seats them more slowly: 36 bolts with nuts about 33 s instead of 16 s on our test machine, 4 bolts 1.8 s instead of 1.2 s. The result is the same.

### Fixed

- A centred hole on a disc with a rectangular tab now sits on the disc axis, not in the tab. Contributed by @Imraanabdalla. (mechvane/mechvane#10)
- **Plugin Mechvane: Design checks, parts with many holes:** the work now grows about in proportion to the number of holes. A plate with 625 holes is checked with about a tenth of the plugin's compute limit; before, the run ended without a result from about 480 to 530 holes, depending on the profile. Holes at an angle gain most: 196 of them beside a chamfer took fourteen times the limit, now a twentieth of it. The findings stay the same. Contributed by @mkinney. (mechvane/mechvane#11)
- A part that needs more memory than one plugin run may use now ends in most cases with "this part is too large for one run" and what to do instead. Contributed by @mkinney. (mechvane/mechvane#11)
- A result larger than the 1 MiB a plugin run may return no longer ends the run without a result: warnings and failures are listed, findings that passed are only counted (`ok_count`), and `left_out` says so. Contributed by @mkinney. (mechvane/mechvane#11)
- A bolted connection through one part file that is linked under two names is refused, as under one name, instead of drilling the file twice. Contributed by @DushsK. (mechvane/mechvane#16)
- **`check_design`, bores at a steep angle:** a few holes that lean by about 60 degrees or more were not recognized as holes and got no finding at all; they are now measured like the others. In the MCP server and in the checks plugin. (#566)
- **`check_design`, blind holes near a ridge, chamfers:** a blind hole that ends up to 3 mm before a ridge, or below a ridge of any angle, is measured to that ridge, and a bore that leans by 15 degrees or more also counts the land up to a chamfer of 45 degrees; these passed before. (#566)

## [0.3.2] - 2026-12-31

### Fixed

- **`check_design`, wedges beside a hole:** where a hole goes through the slope of a wedge and reaches the height of its sharp edge, the wall and the edge distance are measured to that edge at slopes of 46 to 84 degrees too, also where a notch cuts the edge in two; a 6 mm hole 3.6 mm from the edge has a 0.6 mm wall there, not 53.4 mm. A wedge whose sharp edge is blunted by a small upright face is often still missed. In the MCP server and in the checks plugin. Contributed by @mkinney. (mechvane/mechvane#7)
- **`check_design`, countersinks beside a slot:** the web between a countersink and the end of a slot is measured where the countersink is widest, most often at the top face; a countersink that breaks out into the slot's end fails with 0 mm. In the MCP server and in the checks plugin. Contributed by @mkinney. (mechvane/mechvane#7)
- **`check_design`, bores across a cut bar:** where a bore passes the widest place of a round bar that is cut flat, its wall is measured at the flat too, where it is thinnest, also when the bar's end is nearer than its widest place; a rim that runs out sharper than 0.5 mm per mm stays a rim, as on any round bar. In the MCP server and in the checks plugin. Contributed by @mkinney. (mechvane/mechvane#7)
- Opening a file that is already open under a name with other upper and lower case letters (`LID.solidcraft` for `lid.solidcraft`, on a disk that ignores case) returns the open document instead of a second one of the same file. Contributed by @mkinney. (mechvane/mechvane#8)
- An assembly that links a part under such another name finds the open part: `edit_in_place`, bolted connections, `finish_edit`, the parts list and `update_links` no longer miss it, and a rollback keeps its unsaved changes. A SolidCraft window that shows the file under such a name is loaded again after a save. Contributed by @mkinney. (mechvane/mechvane#8)
- **`check_design`, holes near a ridge or a corner:** where a hole goes through both faces of an edge of 90 degrees or more (across a roof below its ridge, or at an angle through the side and the floor of a block), the wall and the edge distance are measured to that edge; a 6 mm hole 3.6 mm below a ridge has a 0.6 mm wall there, not 33.4 mm. In the MCP server and in the checks plugin. (#563)
- **`check_design`, bores at an angle beside an edge:** where a bore that leans leaves a face close to an edge, the land left between its rim and that edge is measured, also when it runs askew to the edge; a 3 mm bore at 45 degrees with 0.5 mm left passed before. A blind hole or a step that ends just behind a ridge, and a hole that leans in a wedge, are measured to that edge too. In the MCP server and in the checks plugin. (#566)

### Known limits

- `check_design` can still pass a thin wall beside an edge that is chamfered, rounded or cut open by the hole, and beside a blind hole that ends just before a ridge. A few holes that lean by about 60 degrees or more are not recognized as holes and are missing from the result without a note.
- The fix for a file under two names is tested on Linux, an earlier state of it on Windows and macOS.

## [0.3.1] - 2026-12-31

### Fixed

- `knowledge_search` finds more entries for questions in everyday German and English (thread depth in aluminium, keyway for a shaft diameter, press fits). A hit for another alloy than the one you ask for is marked `weak`, weak partial matches on later ranks are left out, and a size in mm also finds tables whose range holds it. (#539)
- `check_design` and the plugin Mechvane: Design checks: a sharp inside corner is found where a rib is lower than the wall it meets, and where a rib meets a round drum. Reported by @mkinney. (mechvane/mechvane#1)
- `undercut` finds round grooves in a side face, not only square ones. Other curved faces that look down (a groove with a narrow mouth, a cone on its tip, a dome from below) are listed under `not_checked` instead of passing without a word. Reported by @mkinney. (mechvane/mechvane#2)
- A hole too small to mill gets the reason and the source for milling, no longer the one for 3D printing. Reported by @mkinney. (mechvane/mechvane#3)
- The 1.5 mm corner radius is named as Mechvane's own limit (a 3 mm end mill); the Hubs guide it was credited to asks for a third of the depth. The 6 mm for lying printed holes is named as our own in the same way. Reported by @mkinney. (mechvane/mechvane#4)
- `tests/reference/check.py` uses the SolidCraft CLI that `mechvane setup` downloaded. (mechvane/mechvane#5)

## [0.3.0] - 2026-12-30

### Added

- **`check_interference`:** finds parts of an assembly that run into each other in the current pose, with volume and place, and screws that stand on the bottom of their hole or (in a `bolted_connection`) run past its thread, which SolidCraft's own interference check counts as an intended thread. Threads in their tapped hole and the pressed-in inserts of a `bolted_connection` (also one in a subassembly) are listed as intended, touching faces are no finding. An optional `clearance` also reports gaps that are too small. (#51)
- **`tolerance_stack`:** calculates a 1-D linear tolerance stack-up from a table of links (symmetric `tol`, signed `upper`/`lower` deviations, or ISO 286 classes such as `H7` and `g6`; `normal`, `uniform` or `triangular` distributions with optional `cp`): returns worst-case, RSS, variance contributions ranked descending, and reproducible Monte-Carlo results with 0.135 % / 99.865 % quantiles, plus worst-case compliance and scrap rates against an optional one- or two-sided `spec`. (#312)
- **`check_motion`:** drives a joint (or every movable joint of an assembly, one at a time) through its limits, a full turn or a given range and names the parts that run into each other, the value of the first contact and the range that is free. Threads, inserts and declared contacts count as in `check_interference`; closed loops are followed as far as they close. It works on a copy, the open design does not move. (#458)
- **`tolerance_chain`:** finds the tolerance chain between two parallel flat faces of an assembly over its joints: one dimension per part with its faces and direction, nominal sizes read from the model and checked against the measured distance, then calculated as in `tolerance_stack`. Tolerances come from you (per part, a fit such as `H7/g6` for a shaft in a hole) or from ISO 2768-m/-f when you name it; missing ones are listed, never assumed. Chains that are not unique, or that go over a joint that moves in the direction, are refused with the reason. (#463)
- **`multiply_part`:** puts a placed part (a pin, bush or foot), with its joint, on every equal round hole or stud of the part it is joined to. Equal means the same diameters, depth, steps, thread and direction; taken places are left out and named with what is in them, places of the same diameter that differ are listed with the reason. Every copy gets a joint of its own with the template's settings, which `update_links` and `check_joints` follow. `collisions` names what a placed copy runs into and the template does not. `preview` only lists the free places, `at` picks some of them; if one copy fails, nothing is changed. (#464)
- **`set_variables`, `list_variables`:** shared variables for an assembly. One value, such as a wall thickness, drives user parameters in several part files; changing it rebuilds and saves every part and updates the assembly, or leaves everything as it was when one part does not build. Parameters somebody changed in a part, and parts open with unsaved changes, are reported instead of overwritten. (#465)
- **`shaft_groove`:** cuts a keyway (DIN 6885-1: form A in a shaft, right through a hub) or a retaining ring groove (DIN 471, DIN 472) into a shaft or bore that is there. The dimensions follow from the diameter and come from the knowledge catalog, named with source and check status; a size it does not list is refused, and so is a ring too close to a free end. The groove follows the part, and `run` and `check_design` say when the diameter has left the table row it was made for or the shaft has become too short. With a torque and the hub's material it adds the simplified pressure on the key. (#467)
- **`shaft_calculation`:** calculates a stepped shaft on two bearings from a table of segments, bearings and loads, without a CAD model: bearing reactions, bending and torsion in two planes, equivalent stress per cross-section, deflection and slope (also with overhanging ends and hollow shafts), key pressure and the key length needed, and the basic bearing life to ISO 281. The answer names its sources, its assumptions and what it does not check, above all fatigue strength to DIN 743. (#469)
- **`tools/upstream_watch.py`:** reports new and removed plugins of the SolidCraft Workshop, and `--workshop <keywords>` searches them before a new tool is built. (#480)

### Changed

- **`check_design`, material:** with the profile `cnc_alu` the material now also sets the edge distance of smooth through holes in steel (1.2 × d after EN 1993-1-8; threads, blind holes and slot ends stay at 1.5 × d) and the minimum wall in plastic (1.5 mm), each with its source; the finding names the material. Without a material, or with one the catalog has no value for, nothing changes. The same holds for the checks plugin. (#47)
- **`check_design`:** the result says what was not checked and why (`not_checked`, and in the summary): a slot running lengthwise close to an edge, a thin wall between tapering or curved faces (hollow cone, hollow sphere, tapered rib) and a hole without a measurable side. The verdict stays the same. The checks plugin says the same. (#477)
- Mechvane now uses SolidCraft 0.73.0 (was 0.69.1); `mechvane setup` downloads it. Its interference check can take longer per call: when `check_motion` reports "out of time", pass a larger `seconds`. (#533)

### Fixed

- **`check_design`, edge distance:** a fillet or chamfer between a boss and a rib, or between a lug and its arm, no longer counts as an edge beside the hole, in the MCP server and in the checks plugin; the wall next to it is measured to the boss itself. Rounded notch corners beside a hole still count. (#443)
- **`check_design`, edge distance:** a round outer wall that lies across the hole (a round bar through a forked eye, an eye on a round arm, a plate edge rounded all over) now counts, measured where it is widest if the hole reaches that far, in the MCP server and in the checks plugin. (#452)
- **`bolted_connection`, `update_links`:** a part joined where it lies (`add_joint` with `as_built`) is no longer turned over by 180° when a bolted connection drills it, and plates no longer shift by some micrometres because the hole moved the centre of the face their joint is recorded against. (#459)
- **Joints made as built:** a subassembly inserted into another assembly no longer turns a part over when it is held by a rigid, revolute, cylindrical or slider joint, and its hinges keep their value and limits. `repair_joint` and `update_links` keep the turn of parts about the joint's axis, repair a hinge whose joint lies beyond the end of a hole, and no longer turn a part held by `flush` with `flip`. A joint changed in a file two subassemblies down arrives in the right place. (#462)
- **`update_links` with `repair`:** a part on the rim of a hole stays on that rim and the same way up when the plate gets thicker, and a lid no longer shifts when a hole or pocket moves the centroid of the face it sits on. A chamfer, a counterbore or a slot that shortens or splits the face moves no joint either. A joint that followed its part correctly is no longer reported as moved. (#474)
- **`bolted_connection`:** a washer under the head now also works without counterbore (`washer_head` with `counterbore: false`); it was turned into the plate and the call failed. When no preferred screw length fits, or the preferred one is too long for the blind hole or the insert, the message names the lengths that would fit and `length_override`. (#475)
- **`update_links`:** bolted plates that became thicker or thinner are noticed: the connection is reported as `stack_changed`, and `repair` picks a screw that fits. Before, the screw could end inside its hole with the nut hanging free below it. A hole or spot face that was there before and disappears in the screw hole no longer makes the connection report a lost anchor. (#475)
- **`bolted_connection`:** in a pattern over a step in the plates the longest way decides on the screw, and every air gap is named; with a tapped hole or insert such a pattern is refused. `delete_bolted_connection` and `edit_bolted_connection` say when another connection got a new screw on the way. (#475)
- **`check_design`, what counts as a hole:** the outside of a shaft or bush with a tapped hole in its end is no longer taken for a hole; cut-outs shaped like a circle segment are no longer measured against their own straight side; a countersink deeper than the sheet is recognised as a hole (with its edge distance) and reported; inch threads are checked with their own diameter, and pipe and other threads without a rule say "not checked" instead of passing as a metric tap drill; a counterbore made of two cuts or read from a STEP file counts as one if its diameters and depth are those of a screw head's; any other step is checked as before. In the MCP server and in the checks plugin. (#476)
- **`check_design`, edge distance:** sides that lean against a hole (a drafted wall, a conical rim, up to 45 degrees; an edge chamfer at its outer end) count where they come closest to it, in any position of the part; before, a side leaning more than about 6 degrees was missed. The bounding box no longer counts in directions a hole is tilted against, so a thin tilted plate gets its real distance. Nor does it count where it only touches the part above or below the hole, such as a shoulder further down a shaft. Both in the MCP server and in the checks plugin. (#477)
- **`check_design`, pocket corners:** a flat and a round pocket wall that meet at an angle (a D-shaped bore) are reported as a sharp inside corner, in the MCP server and in the checks plugin. (#477)
- **`update_links`:** a bolted connection made again in a subassembly (a longer screw, the nut further down) now reaches the assemblies above it. Parts that have another file under the same name are linked to it and reported as `replaced`, and joints that sit elsewhere on their parts are made again. Parts you moved and joints you drove in the upper assembly stay as they are. (#485)
- **`update_links`:** when a subassembly could not be brought up to date completely, its status is `incomplete` and `warnings` says which part or joint and why; `subassembly_outdated` names a subassembly file that is itself behind (unsaved changes, a connection that no longer fits its plates, a changed subassembly in it). (#485)
- **`update_links`:** joints that changed in a subassembly, and joints put back with `repair=true`, are edited in place, so motion links, motion studies and limits on them stay. What cannot be kept is named in `warnings` (`motion_link_lost`, `motion_study_changed`). (#485)
- **Faces that share several edges:** where two faces meet in more than one edge (a flat in a round bore, a side with a notch in the middle), those edges now count for both of them. `bolted_connection` finds the top of a plate with a notch in every side, `tolerance_chain` sees a flat wall inside a bore, and `check_design` measures a thread crossed by a round channel to where it ends, in the MCP server and in the checks plugin. Bolted connections made before keep their place. A hole placed in the middle of a face stays in the middle when a side of that face has a notch. (#486)
- **`check_design`, countersinks:** a hole of which only the countersink is left (a sheet as thin as the screw head is high, or thinner) is now measured from the cone's own radius at each height, not from the bore the feature names. The wall to an edge, around the hole and between two of them is the real one at its thinnest place, also 0 mm where the cone breaks out through a side, and a side that leans against such a hole, a rounded edge and a corner beside it count where they are nearest; before, both could pass wrongly. A side that a countersink breaks out through is no longer taken for a broken edge, also where a bore is left. Holes with a bore are otherwise measured as before. In the MCP server and in the checks plugin. (#488)
- **`update_links`:** a part exchanged for another file in a subassembly (`component.relink`, for example a larger bearing) now arrives in the assemblies above it, with its geometry, its row in the parts list and its joints; a joint deleted and made again under the same name there does too. (#490)
- **`check_joints`, `update_links`, `repair_joint`:** joints on an exchanged part are checked against the file the part is linked to now, no longer against the one it had when the joint was made. (#490)
- **`bolted_connection`:** two screws from opposite sides on one axis are no longer anchored to each other's holes. Changing, repairing or deleting one no longer leaves the other with a lost anchor and a screw that is too short. Files with such anchors are repaired by `update_links` with `repair`. A lost anchor now says how to put it right, and `edit_bolted_connection` without changes does so where the connection's own hole is still there. (#491)
- **`find`:** blind holes drilled towards each other from two sides are listed as two holes, each with its own depth and centre; before, they came as one and the second was missing. A bore interrupted by a slot, a cross hole or a wider pocket stays one hole. A narrow piece of a round (a bore with a keyway) is a `cylinder`, not a `plane`. (#492)
- **`check_design`:** blind holes drilled towards each other from two sides are checked one by one, each with its own depth; before, two threads of 8 mm counted as one of 16 mm and passed the thread depth. Both in the MCP server and in the checks plugin. (#496)
- **`find`:** the depth of a bore interrupted by a slot, a cross hole or a pocket always runs from its first to its last end, the gap included. The recesses at both ends of a narrower bore are listed as two holes. (#496)
- **`update_links`, `edit_bolted_connection`, `delete_bolted_connection`:** a bolted connection follows a plate that was exchanged for another file (`component.relink`). A copy with another thickness is reported as `stack_changed`, and `repair=true` drills it and takes a screw that fits; a plate without a hole that suits the screw, or whose hole belongs to another connection, is reported as `hole_missing`, with what to do. The former file stays as it is. (#499)
- **`update_links`:** no longer breaks off when a subassembly has a bolted connection placed on a hole that was there before. (#499)
- **`check_design`, wall thickness:** the wall between a hole and a round side lying across it is also found where the round is widest right at the end of the hole, as on a half-round bar with a countersink, or where a flat cuts the round off before, also at an angle. Both in the MCP server and in the checks plugin. (#501)
- **Hole in the middle of a face:** on a face with notched sides the hole goes to the middle of the whole face, or Mechvane says why it cannot find it; before, it could land beside the middle. A middle in a cutout is refused as well. (#501)
- **`check_design`, thread depth:** a thread that was cut after tapping (a face milled down, a chamfer, a step, a slot or a wider bore over it, the underside removed) now counts only where more than half of its hole's wall still stands, where the full original length was reported as engaged before. When the bore is cut open at its side, the thread is reported as not checked. This closes a false "ok" for shortened threads, in both the MCP server and the checks plugin. (#509)
- **`check_design`, walls beside countersinks:** the wall beside a countersink that still has its bore is measured from the cone, also between two holes, where only the bore counted before. That includes countersinks that end above the widest place of a round bar and those beside a rounded edge. The plugin measures 200 countersinks in one run. (#510)
- **`check_design`, holes across cut round bars:** walls are measured at the thin end of a bar that is cut flat before its widest place, on the falling side of a cut that leans across it, and at the sharp wedge a steep cut ends in. (#510, #514)
- **`check_design`, edge distance:** planar chamfers between a cylinder and a flat face (or between two cylinders) where SolidCraft 0.72+ reports `surface_type: "other"` without `plane_normal` now have their outward normal determined from their straight coplanar edges, both in the MCP server and in the checks plugin; curved chamfers stay without a plane normal, and boss-to-rib or lug-to-arm chamfers no longer trigger false `hole_edge_distance` failures. (#518)
- **`check_design`, wall thickness:** thin walls between a planar face (at any tilt up to 60°, with straight or round edges, including faces that cut into the outer cylinder) and an outer cylinder behind it (such as a straight or tapered hub keyway floor to the hub outside) are now measured and reported under `min_wall_thickness` in both the MCP server and the checks plugin, instead of passing with only the bore-to-outside wall thickness; normal DIN 6885 hub and shaft keyways, D-shafts, chamfered flats and rib-backed walls stay without false alarms. A floor that runs out through the outside without a thin spot in the middle is named under `not_checked`. (#525)
- **`check_design`, wall thickness and edge distance:** flat side faces that end nearer than the hole's radius beside its centre are now measured to their nearest edge instead of extending their plane to the hole axis, while faces broken through by the hole still report their plane distance and 0 mm wall. Planar chamfers starting on a boss or lug are recognised as seams even when their nearest edge lies more than one radius aside. This fixes false 0.00 mm walls at inner corners and sharp lug arms as well as false edge-distance failures on narrow chamfered ribs, in both the MCP server and the checks plugin. (#526)
- After Mechvane changed a file that is open in the SolidCraft window, the window kept showing the old state. It now loads the new file; if that fails, it keeps what it shows and Mechvane says so. (#541)
- **`check_design`, pocket floors in shafts:** a floor whose outline is an ellipse or a spline and may come too close to the outer cylinder is listed under `not_checked` instead of passing silently. The note about faces that run out through the cylinder no longer appears when a rib covers all of the place, and is no longer lost when nearby spots turn out not to be walls. Two faces that meet in an inner corner report the same thin wall once. (#549)
- **`check_design`, inner corners in hubs:** a notch whose flank runs straight away from the hole or undercuts now counts as an edge, where it was passed before. An arm on a stepped, chamfered or rounded hub is no longer taken for one. (#551)

### Known limits

- **`check_design`** can still miss a few rare shapes: a countersink beside the end of a slot, a blind or cross bore at the widest place of a cut round bar, a wedge of about 46 to 60 degrees beside a hole, a countersink in a flat that leans against its axis, a notch behind a groove at 45 degrees and V notches narrower than about 10 degrees. An arm on a hub with a very large chamfer or rounding can be reported although it is fine. Measure such places yourself; they are next on the list.

## [0.2.1] - 2026-12-23

### Added

- **`check_joints`:** checks on every revolute and cylindrical joint whether hole and shaft fit: it names the tightest pair on the axis with diameters and clearance, and fails when the shaft is larger than the hole. Name an ISO 286 fit per joint (`fits={"Shaft in bearing": "H7/g6"}`) to judge the tolerances by the kind of joint, also for rigid ones. (#48)
- Knowledge catalog: a rule that rests on an entry of your private folder (`MECHVANE_KATALOG_EXTRA`) names the work, edition and place in its finding, marked as private, and never shows the quote or the file name.
- Your own rules in the design check: an entry in your private catalog folder (`MECHVANE_KATALOG_EXTRA`) can set thresholds with `regeln`, limited to a profile or material. The stricter value counts unless the entry replaces the public one, and the result lists every decision under `private_rules`.
- **`iso_fit`:** the keyway classes P9 and N9, and a short list of catalog notes instead of the full text of every match. (#423)
- **Knowledge catalog:** independency principle (ISO 8015) against the envelope requirement (E), and how long a parallel key should be in relation to the shaft diameter, each with sources.

### Changed

- **Design check:** the wall around a hole is now also measured to slanted and curved faces, to slot ends and to holes at another angle; the finding gives the point where it is thinnest. A smooth blind hole that only has the size of a tap drill (a magnet or dowel pocket) and is short for a thread gives a warning instead of a failure. The checks plugin does the same. (#407)
- Built and tested with **SolidCraft 0.69.1** (was 0.68.0); `mechvane setup` fetches it and the plugin workflow builds against it. The plugins of 0.2.0 run on it unchanged.
- **Checks plugin:** parts with many holes or bodies are checked in full (225 holes, 40 bodies in our load test); where a run's budget of commands does not reach, the result says what was not measured instead of the whole check stopping. A part with more than about 115 bodies is refused with that reason; `check_design` has no such limit. The plugin now needs SolidCraft 0.69 or newer. (#422)
- `standard_part` and `list_standard_parts` say where a withdrawn DIN standard differs from the ISO part they give (DIN 934, DIN 933, DIN 7991), for example 17 instead of 16 mm across flats for M10. (#424)
- `insert_part` and `update_links` warn when an open part stands before one of its features (`part_end`), because the assembly then shows it without the features behind the marker. (#430)
- **`find`:** filters of the wrong type are refused, and `note` says when the body, occurrence or feature asked for does not exist. (#431)
- **`verify_view`:** `section` takes `plane`, `at`, `offset`, `flip`, `view`, `slice` and `hatch`; other fields are refused. (#431)
- `insert_part` and `update_links` also warn about closed parts that were saved while rolled back (`part_end`), and `insert_part` about the parts of a subassembly. (#430)

### Fixed

- **Design check:** when SolidCraft cannot give the edges, threads or feature definitions of a part, the check stops with that error instead of judging the part without them (a blind hole could pass the thread depth rule that way). When it cannot say on which side of a round wall the material is, the rules that read holes now warn. The checks plugin does the same; since SolidCraft 0.69 a refused command no longer ends a plugin run by itself. (#417)
- **Design check:** a surface body (or an open mesh) no longer passes all rules. The check (and the checks plugin) warns that it is not a solid and names it. (#419)
- **Knowledge search:** English questions that name a norm ("general tolerances ISO 2768 medium") or a pocket depth find their entry; `material` and `process` accept English names (aluminum, milling, 3D printing, injection moulding), and a value the catalog does not know is named instead of returning nothing. (#423)
- **Knowledge entries:** strengths that depend on thickness and product form are listed in full, for example EN AW-7075 plate; entries without a source rank behind entries with one. (#423)
- **Heat-set inserts:** the M8 hole is 9.6 mm as in the ruthex data sheet (the check asked for 10.0 mm). (#423)
- **Standard parts:** a screw, nut or washer file whose parameters were changed is no longer taken for the part in its name. The bill of materials notes what differs, and `bolted_connection` leaves the file alone and makes the standard part beside it. (#424)
- **Blind holes** are drilled deep enough for the tap: the overhang below the thread follows DIN 76-1 (e1, M6: 5.1 mm) instead of four pitches, in `bolted_connection` and in the Bolted connection plugin. When the plate is too thin for that, the message lists what the depth is made of. (#424)
- **Long screws** (ISO 4762 M6 above 30 mm, for example) carry their thread over the standard length `b` from the tip instead of up to the head. A bolted connection whose nut, insert or tapped hole would meet the plain shank is refused. An existing connection that depended on the old thread or hole depth says so when it is edited or repaired, and stays as it is. (#424)
- `standard_part` refuses fine threads such as `M10x1.25` (it was built as a screw 1.25 mm long) and implausible lengths, and long decimal lengths are no longer rounded to six digits in name and parameter. (#424)
- **Deleting:** `delete_feature` names everything that went (deleting a sketch takes the features built on it) and lists later features that fail now under `feature_errors`. (#426)
- **STEP import:** `up="y"` now stands the part up; before, it had no effect. The turn is a move feature `Y up to Z up` in the part; with `split` it is built into the part files. (#426)
- **Assemblies:** `finish_edit` refuses a part whose part end is rolled back instead of handing it to the assemblies without the features behind the marker. `edit_in_place` and `to_part_coords` use the right position in a copied subassembly; a part that stands there several times needs its full path (`Sub:2/Plate:1`). A part whose name is a number is found by its name. (#426)
- **Files:** when a batch fails after a `save` step, the file gets its earlier content back, like the session. `overwrite=True` never replaces the file of an open document. `rename_feature` no longer saves open assemblies: it carries the new hole name into them and lists them under `save_too`. (#426)
- **`run`:** "had no effect" now names the feature and comes only for a feature that should change the material, no longer after a moved hole, a parameter, a name, a colour or a query. A batch that needs more than 200 sketch moves is no longer rolled back, and long batches with many sketches run several times faster. (#426)
- `check_parameters` warns when the part end is rolled back; `run_script` accepts comments that mention `file.` and variables named `app`; error texts keep sketch names with spaces. (#426)
- `run` refuses `component.extract` onto the file of another open document, and `run_script` accepts function parameters named `app` or `file`. (#430)
- **`verify_view`:** the section always shows the cut face. With plane XZ it showed the uncut outside of the part. A section that misses the part is an error, and a section that was on show before is back afterwards, hidden planes included. (#431)
- **`export_gltf`:** parts in an assembly keep their colours, face colours and materials, also in subassemblies and parts with several bodies. A look that cannot be placed is named in `warnings`. The export works on the design in the open SolidCraft window. (#431)
- **`find`:** a feature id or name finds only that feature (2 also found feature 12, "Hole1" also "Hole10"), and a pattern finds its copies. Rims of countersinks, chamfers and fillets are circles with diameter and center, the curve where two cylinders cross is not. A hole drilled `to` a point inside the part is no longer called a through hole. (#431)
- **Design in the open window:** commands that write or read files next to the user's design are refused (`component.split_all`, `component.save_part`, `assembly.propagate`, simulations with an `output_path` and others), however the command name is spelled. (#431)
- **Data loss:** `run` and `command` recognise a command under any spelling (`File.New`, `file.save_as `) before it swaps the design of a document or saves over another file. (#431)
- **Design check:** a hole in the centre of a rounded plate corner, or in a boss, no longer hides a notch or another edge beside it: the distance to that edge counts (it was reported as "ok"). The checks plugin does the same. (#407)
- **Design check:** a rib or a wall that meets a boss no longer makes an edge distance fail at the seam, as long as the seam is not rounded or chamfered. (#407)
- `measure` names the `occurrence` of bodies in copied subassemblies, and `find` finds their faces, edges and holes. (#430)
- `find` holes in an assembly: `body` narrows the search in parts with several bodies, and each hole names its body as the assembly does. (#430)
- `verify_view` keeps switched-off hatching, the undo history and an open redo; if somebody worked in the window meanwhile, a warning says what is lost. (#430)
- `export_gltf` exports the colours of a part's inner components and of their copies. (#430)
- `run_script` accepts variables and parameters named `file`, `window` or `app` that are taken apart (`({file}) => …`) or have a default. (#430)
- `bolted_connection` picks a length that fits when the thread of the next preferred length would sit too deep (M8 to M12 into plastic: 75 mm instead of a refused 80 mm), and warns that it is not a preferred length. (#430)
- Long socket screws made by an earlier version, with thread up to the head, are not reused in silence: the connection makes a file of its own and says why, and the bill of materials names them. (#430)
- `bolted_connection` keeps a file of yours, or another standard part, that has the file name of the part it needs, and says so when it makes an outdated standard part file anew. (#430)
- The hint on `DIN 7991` screws longer than 125 mm gives the thread length DIN 7991 has for that length. (#430)
- Three questions of the topic dossiers that had only an entry without evidence are open again. (#430)
- **Lost sessions:** when SolidCraft crashes or does not answer in time, Mechvane says that the changes since the last save are lost and how to go on. `close_document(discard=True)` drops the document, `open_document` on the same file loads the saved state again and says so, `list_documents` marks it with `session_lost`, and with autosave the other documents keep working. Before, the document stayed blocked until the server was restarted. (#431)
- **`mechvane check`:** warns when the part end is rolled back (the verdict then holds for the unfinished part only), no longer ends with exit code 1 when the output cannot hold a sign such as ≥ (cp1252), and refuses an empty file name instead of checking the open window. (#431)
- **`mechvane setup`:** an archive left in the cache is checked against its SHA256 and downloaded again when it is damaged; network and disk errors give a plain message instead of a traceback. A missing `solidcraft-cli` points to `mechvane setup`. (#431)
- `docs/installation.md` no longer names an outdated SolidCraft version: `mechvane setup` tells which one belongs to your Mechvane. (#431)
- **Nine knowledge catalog entries added just before 0.2.0** were released without the entry-by-entry reading the 0.2.0 notes describe. They are now read against their sources. The values taken from the sources were right; two statements were wrong: misalignment and bearing clearance are covered by ISO/TS 16281, not by the modified rating life, and the keyway example gave the load-bearing height in the hub (3 mm for 12×8) as the hub keyway depth. The a1 factors of ISO 281:2007 are now separate from the older ones, and Hanser's standard keyway fit is given as P9.

## [0.2.0] - 2026-12-22

### Added

- New SolidCraft plugin **Bolted connection** (`mechvane-bolted`): pick a face, a sketch point or the rim of a flange and get the whole connection in one step. It drills every part of the stack, seats screw, washers and nut from SolidCraft's own parts library, joins them, picks the screw length for the stack and, for a blind thread, the engagement for the material with its source. One undo takes it all back, and a connection that would clash with a neighbour is not built. Bolt circles, countersunk screws and tapped holes included; your agent runs the same entry.
- Tightening torque and preload for M5, M14, M16 and M20 (8.8, 10.9, 12.9; friction 0.14) in the knowledge catalog.
- Design checks name curved faces that overhang (a cone, a lying cylinder, a rounded bottom edge) as a warning, and inside corner radii drawn in a sketch as they do fillets. The plugin asks for `inspect.overhang.report`, read-only, too.
- Design checks find thin walls without a hole, such as a shell or a rib, measured by SolidCraft between flat faces. The same in the SolidCraft plugin, which asks for one more read-only command (`inspect.machinability`).

### Changed

- The knowledge search says what a hit does not cover: each hit lists the words of your question it does not contain (`missing`, instead of `matched`), and an answer that is probably a gap is marked `weak`. So your agent can see that a neighbouring entry is no answer and report the gap. The ranking is tuned anew on a larger set of questions.
- Built and tested with **SolidCraft 0.68.0** (was 0.67.0); `mechvane setup` fetches it and the plugin workflow builds against it.
- Replies too long for an agent are shortened with advice on how to ask for less: a wide `list_commands` filter gives ids and labels, long query replies in `run` and `command` are cut. What a change returns is never cut.
- The checks plugin now reports the version of the release it ships with (it said 0.1.0 before); the package check fails if `plugin.json` and `pyproject.toml` disagree. The plugin approval hash includes the manifest version, so each plugin update asks for approval again.

### Fixed

- **Knowledge catalog checked entry by entry:** every entry was read against its sources and the corrections were checked a second time. Wrong formulas and values are fixed (minimum weld throat, equivalent moment of shafts, spring clearance, ISO 2768-1 coarse class, zinc coating thickness, plastic bearing clearance and others), statements no source carries are gone or marked, and several materials now state the strength that holds for the product form named.
- Thread engagement in brass is 1.5 × d (was 1.2 × d, unverified), now with its source; a shorter thread in brass is reported.
- Bolted connections refuse unknown fields in `placement`, `pattern` and `fasteners` and name the valid ones. Before, a misnamed field such as `count_x` was ignored and only one screw was built.
- The design check no longer takes a through hole drawn in the profile of a plate for a blind hole, nor the bend of a sheet metal part for a slot. A material without a thread depth (copper, PETG) leaves only the threads unchecked, with a warning, instead of stopping the whole check. The same in the SolidCraft plugin.
- Your work is safer: `run` and `command` no longer put another design into an open document or save it under another name unnoticed; `save_document(path)` saves to a new file, also when the old one was changed elsewhere; a joint that cannot be repaired stays; `export_gltf` writes only `.gltf` files in the workspace.
- Inputs that were ignored without a word are refused with the valid fields named: filters of `find`, the `rotate` of `insert_part`, fields and double names of joints and constraints, the section of `verify_view`. `find` gives the total number of matches, a failed `insert_part` leaves nothing behind, and `measure` and `check_design` warn while the end of the part is rolled back.
- Design checks: a hole behind a rounded outer corner is no longer said to have no wall, a pin left by a ring cut is no hole, and a tube is judged by its wall only. `find` calls holes drawn in a profile through holes.
- Design checks: a thread through a fork counts the longest lug, not the sum of both.
- The bill of materials no longer shows a mass that does not belong to the named material (it says what to assign instead) and lists components modelled in the assembly itself. ISO 286 tolerance M6 for 250 to 315 mm is -9/-41 µm.
- Bolted connections: an air gap between the plates counts to the screw length and is reported, as is a plate that covers the screw head; a pattern without spacing and a name already used are refused. A failure keeps unsaved work, a plate that left the screw axis is reported, and a hole that could not be found is named.
- Bolted connections: two connections named `Lid` and `Lid_1` no longer block each other, and repair never drops a plate that left the stack: it stops and names it.
- Bill of materials: parts modelled inside a subassembly, loose bodies and missing part files are named instead of left out without a word, and the CSV has a column with the reason for a missing mass.

## [0.1.6] - 2026-12-19

### Added

- The checks plugin's `all-rules` entry returns the overall `verdict`, `summary`, `profile` and each rule's `ok_count` like `mechvane check`, and uses the profile saved in the part file when no `profile` is given.

## [0.1.5] - 2026-12-18

### Added

- Plugin workflow: upload `mechvane-checks.zip` built on Linux as a workflow artifact, verify `plugin check`, `plugin.inspect` and `plugin.install` dry-run against the pinned SolidCraft CLI, and automatically attach `mechvane-checks-<version>.zip` with its SHA256 checksum to the GitHub release on `v*` tags.
- `docs/installation.md`: added a Plugin section describing how to download the release ZIP and install it via `plugin.install` without a Rust toolchain.

### Changed

- Built and tested with **SolidCraft 0.67.0** (unchanged from 0.1.4).
- Checks plugin (#372): the thread depth rule follows the material like the Python checks do (argument `material`, else the material saved in the part file, else the material assigned to the bodies) and names it in the message. The material table, its aliases and the ISO tap-drill table now live once in `mechvane/data/thread_engagement.json`, read by Python and embedded in the plugin. The plugin additionally asks for `component.metadata` and `inspect.measure`, so SolidCraft shows a new approval prompt after the update.

### Fixed

- Catalog search (#354): the `back out` and `backing out` glossary phrases match again (phrases made only of stop words are found in the unfiltered word sequence; `out` stays a stop word, so questions with "work out" or "find out" keep their hits), and nested lists and dicts inside `geltungsbereich` no longer raise `TypeError` in `_entries_sig`.
- Catalog search (#354): remove question-derived phrases from `mechvane/data/katalog_glossar.json` and derive missing English glossary entries from the catalog side. The earlier published holdout hit rate (`en` 0.944) was too high because of this; the corrected value on h01–h44 is `en` 0.833. A new small holdout (`h45`–`h68`, written after the glossary was frozen) gives `en` 0.900, `de` 1.000; `fragen.jsonl` `en` 0.900, `de` 0.935.

## [0.1.4] - 2026-12-17

### Added

- The **Mechvane checks plugin** now covers all ten design rules: thread depth (`thread-depth`) and heat-set inserts (`heat-set-insert`) join the other eight, each with its own icon in the Holes group and in `all-rules`. The plugin and the Python rules give the same findings on the reference parts and on a new threaded-holes test part.
- **`run_script` tool** (needs SolidCraft 0.67): run a TypeScript program in SolidCraft's code mode on a document, with the same reply as `run` (delta, warnings, failed-feature report, explained errors). Steps can state what the model must measure (`expect`), the run stops at the first wrong step and leaves the document as it was, and `dry_run` measures and takes everything back. Files and windows are off limits inside a script.

### Changed

- The `mechvane-checks` plugin has its own icons for every check and groups the ribbon buttons (Holes, Walls, Make) behind one button each with a drop-down; `all-rules` stays a button of its own. Needs SolidCraft 0.66 (`ribbon_groups`).
- Built and tested with **SolidCraft 0.67.0** (was 0.66.0); `mechvane setup` fetches it and the plugin workflow builds against it. SolidCraft 0.67 adds code mode (`run_script`, a TypeScript program per call); Mechvane tests pass unchanged on it.

## [0.1.3] - 2026-12-17

### Added

- The `mechvane-checks` plugin shows the findings of `all-rules` in a docked panel (one plain-text row per finding: status, rule, part/face, actual, limit, finding, source, quote); a click selects the face, edge or body in the 3D view and frames it. The JSON result for agents is unchanged (except the `source` of `min_wall_thickness` under `cnc_alu`, see below). Needs SolidCraft 0.66.

### Changed

- Catalog search (#324): keep English glossary keys active regardless of catalog document frequency and weight their German targets above raw English terms, keep short-token prefix keys (`ip rating`, `pv limit`, `tr thread`, `k factor`) intact, refine German suffix/past-participle stemming and compound matching, and add catalog-side engineering terms to `mechvane/data/katalog_glossar.json` (English hit@5 improved to 0.967 on the evaluation set and 0.944 on the expanded holdout set without loss on German queries).
- Built and tested with **SolidCraft 0.66.0** (was 0.60.0); `mechvane setup` fetches it and the plugin workflow builds against it. SolidCraft 0.62 and later save designs in design format 89 or higher: older SolidCraft versions open them with a warning. New fillets keep the edge past a short face since SolidCraft 0.62 (`overflow: keep_edges`). The `mechvane-checks` plugin needs SolidCraft 0.66 (its manifest uses `host_ui`).

### Fixed

- Design checks (`check_design`) no longer misclassify patterned or mirrored edge fillet copies whose `:blend(...)` face name was dropped by SolidCraft (such as the rib fillets in `rippenplatte`) as Ø 4 holes / slot ends.
- Catalog search (#324): require at least one direct (non-compound) alphanumeric match on multi-concept partial matches before returning hits (`empty_ok` 0.778 on the evaluation set and 0.600 on the holdout set).
- Catalog search (#324, follow-up to #323): mark private neighbours with `privat: true` in `knowledge_entry`, switch material and process filtering to token-based matching to prevent false substring hits (such as `PA` matching `Passivierte Metalle` or `Stahl` matching `Edelstahl`), and cache the search index by content signature across repeated `katalog.load()` calls.
- Design checks with the `cnc_alu` profile show the CNC source and statement for `min_wall_thickness` instead of the FDM text.
- Catalog search (#355): also index the space-separated form of hyphenated glossary keys so queries match regardless of whether the joined token is in the catalog or typed with spaces (e.g. `k-factor`/`k factor`, `o ring gland`, `e-clip`, `non-locating bearing`), bound `Index.expand` `alt_stem` matches to at most +3 characters over the stem (`gehaertet` no longer matches compounds like `haertepruefung` at `STEM_FACTOR`), and allow shorter inflected base forms in `Index.expand` (e.g. `aenderungen` -> `aendern`).

## [0.1.2] - 2026-12-14

### Added

- `mechvane check --short`: one line per rule (status, rule, value, threshold) followed by the verdict, without source blocks or quotes.
- Learning knowledge catalog ([ADR 0005](https://github.com/mechvane/mechvane/blob/main/docs/adr/0005-lernender-katalog.md)): `knowledge_gap` records a question the catalog cannot answer yet (privately, on your machine) and shows matching entries and topic dossiers; `knowledge_topic` reads a topic dossier with its guiding questions and a maturity level derived from the linked, sourced entries. `python3 -m mechvane.themen` checks dossiers and lists the next open questions.
- Private book search (#280): with `MECHVANE_BOOK_DIR` pointing at the page cache of a book you own, `python3 -m mechvane.buch index` builds a local full-text index (SQLite FTS5, nothing leaves your machine) and the MCP tools `book_search` and `book_page` find the page with its printed page number and a short passage. Only works cleared for this are indexed; Mechvane ships no book text.
- `connect_window` warns when the SolidCraft app and the CLI Mechvane drives it with differ in major or minor version (#281). The app's version is read from its control channel, because the bridged CLI answers with its own.
- Knowledge catalog search for agents: `knowledge_search` ranks catalog entries for a question in German or English (optional area, material and process filters) and returns the statement, values with units, scope, check status and one source per hit, with the words that matched; `knowledge_entry` returns a whole entry with its neighbours (`gilt_fuer`, `leitet_ab`, `widerspricht`, `ersetzt`). Hits are ranked by shared words, not meaning, so an agent still checks that a hit answers its question. `knowledge_gap` now points to the search first.
- Plugin `mechvane-checks` (U3): the rules `horizontal_hole`, `hole_depth_ratio`, `countersink_clearance`, `printability`, `pocket_corner_radius` and `undercut` as plugin entries next to `hole_edge_distance`; the entry `all-rules` takes a profile. The design profiles now live in `mechvane/data/design_profiles.json`, shared by the Python checks and the plugin.
- Plugin `mechvane-checks`: the rule `min_wall_thickness` (wall to edge, wall between holes, smallest body dimension) as entry `min-wall-thickness`, included in `all-rules`.

### Changed

- Built and tested with **SolidCraft 0.60.0** (was 0.43.0); `mechvane setup` fetches it (about 140 MB); on macOS the CLI now comes as one archive per architecture (Apple silicon or Intel), because SolidCraft no longer ships a universal CLI. Newer SolidCraft versions bring the plugin interface and `inspect.classify_points`, which Mechvane's checks use next. Mechvane adapts to what changed: projected circles in sketches, STEP import, the mesh export, parts that fail in an assembly (`update_links`), and world coordinates in assemblies.
- On Windows with only Intel graphics `solidcraft-cli … --save` crashed in the Intel Vulkan driver up to SolidCraft 0.52.0, the last version checked without a workaround (the app itself starts on Direct3D 12 since 0.52 according to its release notes); set the user variable `WGPU_BACKEND` to `dx12` for your own command-line calls (Mechvane does this itself for the command line it starts).
- Design checks and hole queries now classify ambiguous cylindrical faces via SolidCraft's read-only `inspect.classify_points` instead of temporary probe sphere cuts, leaving the document revision unchanged and running faster on cold models. Older SolidCraft versions without `inspect.classify_points` and mesh bodies fall back automatically to probe cuts.
- `mechvane check --short`: include finding counts when a rule has multiple findings, append the picked finding's `location.face` (`at <face>`), and show `material: <name>` before the verdict when a material is set.
- `check_design` and `mechvane check --json`: passing (`ok`) checks are now only counted per rule (`ok_count`) unless `verbose=True` (`--verbose` in the CLI), the duplicate `checks` list was removed, and each rule's catalog `source` is included once per rule instead of on every finding. Warnings and failures keep location, value, threshold, and rule source.
- A centred hole (`centre: true`) is refused in an assembly (including the assembly open in the SolidCraft window): it would edit the assembly's timeline instead of the part file (#281).
- Designs that Mechvane saves with SolidCraft 0.60.0 use SolidCraft's design format 85: open them in SolidCraft 0.60.0 or later. Designs from every earlier version still open (#282, #322).
- `mechvane setup` fetches SolidCraft's standalone CLI archive on Linux and Windows instead of the full app archive (about 140 MB instead of about 185 MB, #284).

### Fixed

- Centred holes on circular faces (`centred_hole_commands`) now read the projected curve id from `sketch.project` (`created.curves`) at runtime instead of guessing it from `session.engine_version`, so connect mode works even when the connected SolidCraft app differs in version from `solidcraft-cli`.
- Assembly `measure` and occurrence midpoint calculations now detect at runtime whether SolidCraft reports assembly body bounding boxes in world or part coordinates rather than relying solely on `session.engine_version`, avoiding double-transformed coordinates when CLI and app versions differ in connect mode.
- `bolted_connection` now stops and rolls back when a bolted part cannot be reloaded (a feature fails) instead of keeping its old bodies; failing unrelated parts are still reported as `link_blocked`.
- `connect_window(..., "auto")` and `mechvane check`: group answering control ports by PID (preferring `current.port`) so one SolidCraft instance with multiple ports no longer fails with "several SolidCraft windows are open", and check `<port>.pid` on Windows via `OpenProcess`.
- With a connected SolidCraft window, an axis given as `{origin, dir}` (for example in `solid.pattern.circular` or `solid.revolve`) is no longer refused as if `dir` named a folder. Paths, including path lists, are still refused.
- `modeling.run_commands` (`run`): handle SolidCraft 0.53's "features fail after this batch ... The design is kept as built" batch error by reporting the newly failing features in `feature_errors` (with `sc_locate` location and obstacle) and `warnings` as on SolidCraft 0.52, while keeping genuine rolled-back batch errors as raised errors.
- Catalog search (#332): split the glossary into English terms (`en`) and German synonyms/norms/material codes (`de`); German/code keys now switch off as soon as the catalog uses them in content fields (ignoring source headings in `stelle`), while English keys stay active until their words occur in at least 1% of catalog entries (minimum 2), preventing English retrieval from degrading as the catalog grows.
- Catalog search (#332): return no hits instead of unrelated entries when the best partial match falls below `MIN_SCORE` (2.0) or matches only one distinct catalog word on a question with at least three concepts, so `knowledge_search` points to `knowledge_gap` on uncovered topics (`empty_ok` > 0).
- `knowledge_gap` lists related catalog entries again for weak partial matches (it ignores the empty-result threshold that `knowledge_search` uses), so a gap report shows candidates to cross-check.
- Catalog search: English questions found fewer entries as the catalog grew (hit@5 English 0.767 to 0.633), because glossary keys such as "snap ring" were switched off as soon as their words appeared in a single catalog entry. The limit is now two entries (0.733).

## [0.1.1] - 2026-11-27

### Changed

- Built and tested with **SolidCraft 0.43.0** (unchanged); `mechvane setup` fetches only the SolidCraft command line now.

### Removed

- The browser workspace `mechvane ui` and the start menu entry `mechvane shortcut`: you model by hand in SolidCraft's own app, and Mechvane connects to the window you have open (`connect_window`, `mechvane check`).
- `mechvane setup` no longer downloads the SolidCraft web app; it fetches only the pinned SolidCraft CLI (about 60 MB less to download, about 175 MB less on disk).
- Caches of earlier versions (`~/.cache/mechvane/demo`, `solidcraft-web-*`) are no longer used and can be deleted by hand.

### Fixed

- `measure` on an assembly no longer doubles the placement of its parts with SolidCraft 0.50 and newer (those versions already report assembly bodies in world coordinates). The version is read from the SolidCraft process when the session starts.

## [0.1.0] - 2026-11-27

### Changed

- First release without the alpha label. Version 0.1 is for working with the SolidCraft app you have open: your agent and you on the same design (`connect_window`), `mechvane check` with the source behind every finding, a bolted connection that comes and goes in one call, and a step-by-step install guide for Windows and Linux. Built and tested with SolidCraft 0.43.0.

## [0.1.0a26] - 2026-11-27

### Added

- `add_joint(..., as_built=True)`: joins already-positioned parts via SolidCraft `joint.as_built` without moving or rotating them, and records both side anchors for `check_joints` and `update_links`.
- `add_joint`: warns with distance and rotation angle when `joint.create` moves or rotates part `b`, hinting at `as_built=True`.
- `bolted_connection` warns when a part that was already in the assembly moved while the connection was made (the assembly is solved again and an earlier joint can put a part back to its stored pose).
- `connect_window` attaches the design open in the running SolidCraft window (`solidcraft-cli mcp --connect`): reading tools and `run` work on it, saving stays with the user. Stale token files, several windows and a dead port give a plain message instead of a hang.
- `mechvane check [file] [--profile fdm_0.4|cnc_alu] [--material NAME] [--json]`: runs `check_design` from the terminal on a `.solidcraft` part file (headless) or on the active design in the running SolidCraft window, printing each finding with rule, value, threshold, catalog source and quote (exit code 0 without error-level findings, 1 on failures, 2 when no window or invalid input).
- `docs/installation.md`: step by step for Windows and Linux (virtual environment, `mechvane setup`, connecting your agent, the open SolidCraft window, a first flange).
- Knowledge catalog: new entries from the nightly runs (fasteners, bearings, 3D printing and CNC rules, adhesives, material data), each with its sources and a quoted passage.
- Catalog entries can name a book or works standard as a literature reference (`werk`, `auflage`, `stelle`) instead of a web page; quotes and local files stay out of the public catalog. A folder named by `MECHVANE_KATALOG_EXTRA` is loaded as a private part of the catalog (faulty files there are skipped with a warning).

### Changed

- Built and tested with **SolidCraft 0.43.0** (unchanged); `mechvane setup` fetches it. Newer SolidCraft apps are not covered yet: please use 0.43.0 with this release.
- Knowledge catalog: a sample check of 26 entries against their sources corrected or removed unsupported statements in 18 entries. Three entries without a usable source are marked `nicht_belegt`.
- Seven entries that cited only a web site's start page now cite the page that carries the table.

### Removed

- The workaround that cleaned up the empty scratch folders of old SolidCraft servers (fixed upstream in 0.41).

### Fixed

- Deleting a bolted connection, importing a STEP file and save steps in `run` now check the connected SolidCraft window before they write: with unsaved changes there they refuse before the first change, so no connection is left half deleted. A failed bolted connection no longer rewrites or reloads files it never changed.
- A file Mechvane writes while it is open in the connected SolidCraft window (a bolted connection drills into a part, for example) is shown again in the window afterwards, so a later save in the app no longer writes the old state back. With unsaved changes in the window, Mechvane refuses instead of losing either version.
- `bolted_connection`: creates standard part files next to the assembly instead of in the workspace root, so assemblies in workspace subfolders keep self-contained links without `../` paths or `file_missing` errors when opened from the subfolder.
- `add_joint` and `bolted_connection` (`moved_parts_warnings`): measure part displacement at the occurrence's bounding-box midpoint instead of its coordinate origin, so rotating an off-center part reports the actual part shift rather than the origin swing.
- `bolted_connection`: rollbacks on mid-build errors now also close and remove newly created standard-part files instead of leaving them behind next to the assembly.
- `delete_bolted_connection`: update links and repair remaining joints after removing holes so pre-existing planar joints whose face centroid shifted are restored to `ok`.
- `edit_bolted_connection`: rollbacks on error now also restore foreign part files modified when `delete_bolted_connection` repairs remaining joints or bolted connections via `update_links`, as well as pre-existing standard-part files overwritten during the operation.
- `delete_bolted_connection`: return `warnings` from `links.update_links(..., repair_moved=True)` in the response so `link_blocked` and failed-repair warnings reach the caller.
- `bolted_connection` / `edit_bolted_connection`: rollbacks now restore overwritten pre-existing standard-part files byte-for-byte and only delete standard-part files created by the failing call itself.
- `connect_window` skips ports whose SolidCraft process is gone, takes IPv6 addresses, and says what to do when the app uses its own token or control folder. The window's assembly reads relative part paths from its own file's folder and follows a "save as" in the app. A feature name with a dot is no longer mistaken for a file.

## [0.1.0a25] - 2026-11-21

### Added

- Sourced knowledge catalog entries and `RULE_SOURCES` mappings for the five remaining design check rules: `min_wall_thickness`, `hole_edge_distance`, `thread_depth`, `printability`, and `countersink_clearance`.
- Design-rule reference baselines for `flansch`, `gehaeuse`, `rippenplatte`, and `fehlerplatte` (`fdm_0.4`, `cnc_alu`) with comparison script `tests/reference/check_design_rules.py` (`--update`).
- The live demo has the command dialog too (Ctrl+K): every SolidCraft command with a form from its schema, a pick in the view, preview and undo, computed by SolidCraft in your browser. Commands that need Mechvane on your machine (file import and export, its own handling of renames, deletes and joints) say so and are available after installing Mechvane.
- The command dialog (Ctrl+K) now runs commands that read or write a file: import and export of parameters, bill of materials, motion data, DXF and bend tables, STEP/STL/3MF/OBJ export, meshes, images and point clouds. The file is chosen from the project folder or named there; nothing outside it is read or written, and design files are never overwritten.
- In a sketch, Ctrl+K offers all of SolidCraft's sketch commands (draw, constrain, modify, pattern, inspect). Each one is a step of the sketch's own undo, and fields for curves, points and constraints offer the ids of the open sketch.
- In a sketch, the command dialog previews a command in the sketch before you run it, and its Pick button takes curves and points from clicks in the sketch. Text can use a font file from the project folder.

### Changed

- In the sketch command dialog, 3D sketch commands (`sketch.line3d`, `sketch.arc3d`, `sketch.point3d`, `sketch.spline3d`, `sketch.move3d`, `sketch.include_3d`) now prepend a hint to switch the sketch to 3D first (`sketch.options` with `sketch_3d: true`).
- The command dialog names a reason for `view.*`, `render.*` and `select.*`: they act only on SolidCraft's own window, which Mechvane drives in the background, so they stay with SolidCraft.

### Fixed

- Edit Hole dialog now preserves diameter expressions (such as `4 + 1` or parameter names) when reopening, omits empty fields instead of serializing them as strings, and sends numeric values as string expressions so editing holes with edge references succeeds.
- The design check measures the wall behind the rounded ends of a closed slot again: a slot end too close to an edge is reported, while open slots and edge notches still give no false hole findings.
- The pointer stays a hand while you hover a face to pick it (hole position, face choice).
- The dimension preview shows what a click places: horizontal or vertical when pulled past an end of two points, and the angle of the sector the pointer is in for two lines.
- Switching to the Model page with a sketch open only leaves the page once the sketch is finished; otherwise the status line says why.
- A successful projection in the sketcher replaces an earlier error message in the status line.
- The local workspace serves every script of its pages by name, including the ones loaded on demand (agent replay, demo kernel), so no module is missing any more.
- Command dialog: previewing a command that writes a file now shows the no-preview note even while the file name is still incomplete (path validation runs when you confirm with OK).
- Command dialog in a sketch: `parameters.change` now offers existing parameter names as choices in its `name` field.
- Undo was sometimes missing right after the workspace opened: the first requests of the page created the list of steps twice, and a step made in the first list was lost when the second replaced it. The list is now created once.
- The knowledge catalog is now part of the installed package. Before, design-check findings in a `pip install` showed no source ("Failed to load rule sources from katalog"); `mechvane/katalog_data/` now carries all catalog entries.
- In construction mode, edges and origin axes you project into a sketch become construction geometry, as in SolidCraft.

## [0.1.0a24] - 2026-11-17

### Added

- Sketch: dimensions are drawn as dimensions. Lengths and distances get extension lines and a dimension line with arrowheads, outside the shape; horizontal and vertical distances run along the sketch axes; a diameter or radius gets a leader through or from the centre; an angle gets an arc between its lines. With the Dimension tool, the dimension shows as a preview right after the first click and follows the pointer until the click that places it. Constraint symbols moved to the inner side of their line, away from the dimension. (#132)
- Picking in the view shows what a click would take: in Revolve the sketch line, model edge, origin axis or profile under the pointer lights up, and edge picks (fillet, chamfer, the command dialog) highlight the edge. The pointer turns into a hand over anything pickable, also over faces when a dialog picks a face. (#133)
- Sketch: **Project Geometry takes the origin axes** too. While the tool is on, the X, Y and Z axes are shown; the nearer of model edge and axis is taken, and both light up under the pointer before the click. An axis in the sketch plane comes in as a linked line, the axis across it as a linked point, as in SolidCraft. Projecting something twice now says so instead of an error. (#137)
- Sketch: line types as in SolidCraft's palette. **Format → Normal / Construction** (or X) turns the selected curves into construction geometry (dashed, no profile) and back in one undo step; with nothing selected it switches the drawing mode, so new curves are drawn as construction geometry. Works in the live demo too. Centerlines follow once SolidCraft reports them in `sketch.inspect`. (#138)

### Fixed

- Design check: the rounded end of a slot or cut-out that is open to an edge, or a half-round notch in an edge, no longer counts as a hole 0 mm from the edge (it failed `min_wall_thickness`, `hole_edge_distance` and `printability`). Such rounds count as walls now, so a real hole next to them is still checked against them. A hole made with the Hole feature that breaks out over an edge is still reported. (#130)
- File → Open in SolidCraft with a sketch open finishes the sketch first and then opens the part, instead of a blank page on "Loading SolidCraft…". The Model page says why when it cannot open a document, and reloading the Check page during a sketch no longer fails with "the agent is working on the files". (#134)

## [0.1.0a23] - 2026-11-17

### Added

- Live demo: **Watch an agent session** plays back a real, recorded agent session on the bracket example: the request, every tool call, the agent's words, the hole moving (with the ghost of the state before and "Last step"), and the design check turning green. Pause, Stop, Watch again, Reset demo; no key and no installation needed. (#124)
- `tools/record_replay.py`: turns the events of an agent session in `mechvane ui` into such a recording (pauses shortened, paths removed); the demo build computes the model after each change with the same functions as the MCP tools. (#124)
- Workspace: **Ctrl+K searches every SolidCraft command** (ranked as in SolidCraft's own command box) and opens a form built from the command's description in SolidCraft: expressions, numbers, choices, switches, text, points and lists, with JSON for the rest and for commands without a schema. Preview shows the result without saving; OK saves and puts the step on the same undo list as the other dialogs and the agent. A command that only reads shows its answer in the dialog. Sketch-environment commands, file paths and the joint commands Mechvane owns follow in a later step. (#128)
- Command dialog: fields for edges, faces and bodies have a **Pick** button: click them in the view (again to remove one from a list); picked edges and points are shown in the view, and faces selected before Ctrl+K fill a faces field. Modelling commands are offered in parts only, as the feature dialogs. (#128)
- Web UI API: `GET /api/commands`, `GET /api/command?id=…` and `POST /api/feature` with `generic: true`. (#128)

### Changed

- Agent chat events: the finished `tool` event carries the tool's whole input in `params`. (#124)

### Fixed

- Replaced fixed `wait_for_timeout` waits and the F2 rename retry loop in `tools/ui_smoke.py` with condition-based DOM/state waits, added step names to error messages, and added `UI_SLOW` CPU throttling support (#87).
- "Open in SolidCraft" (Model mode) no longer stays blank on "Loading SolidCraft…": the local server did not serve `demo_check.js`, so the page script stopped at its first import. (#135)
- Create 2D Sketch on a face: a click or tap close to an edge no longer fails with "face point is ambiguous"; the workspace now sends the face it hit along with the point. Starting the sketch (in the live demo, SolidCraft loads first) and its errors now show over the view, so they are seen on a phone too.

## [0.1.0a22] - 2026-11-16

### Added

- `bill_of_materials` MCP tool and `GET /api/assembly/bom` UI endpoint: structured or flat bill of materials for assemblies (item, designation, count, file, material if assigned, mass, and standard norm and size for standard parts from `bolted_connection` or Place Standard Part), with optional semicolon-separated UTF-8 CSV export inside the workspace. (#49)
- MCP tool `check_parameters(document, set)`: tries parameter values and puts the design back, returning volume, bounding box and mass per body, the body count, the cylindrical faces (where the holes are), and errors. A value that cannot be built often shows only as no body. (#108)
- Skill `varianten`: tries parameter values of a part (which parameters drive, how many variants, per-variant status and design-check findings) and writes a manifest, without touching the base. Uses the new `check_parameters` tool. (#108)
- Design check: findings of rules backed by the knowledge catalog (horizontal holes, heat-set inserts, pocket corner radius, hole depth, undercuts) carry a `source` (entry, title, link, place, verbatim quote). The findings panel shows it under "Source" and says so where the catalog has no source yet. (#120)
- See what changed: after each step (yours or your agent's, and after Undo) the model shows the state before as an amber ghost, the model browser marks new and changed features, and a "Last step" bar above it lists what was added, changed or removed, with Hide/Show. Works for parts (not yet for assemblies) and in the live demo too. (#121)
- Assemble tab: **BOM** opens the parts list of the assembly: position, designation, quantity, standard and size, material and mass, subassemblies indented or counted in ("Flat"), and Export CSV (semicolons, UTF-8). (#88, #49)

### Changed

- Live demo: runs on SolidCraft 0.43 again. Its web app (168 MB) is served in pieces that the page joins and checks against the release file, since GitHub Pages holds no file over 100 MB. (#119)
- Findings of the web UI name their origin in `origin` (`design_rules`, `links`); `source` now holds the catalog source. In `check_design`, `source` is an object instead of a URL.

### Fixed

- Live demo and `mechvane ui --demo`: the demo bracket shows a design-check finding again (a hole 6 mm from the edge, where 1.5 d = 9.9 mm is needed); click it to see the bore highlighted. Since SolidCraft 0.40 the old countersink example no longer notched the wall. (#109)
- Parts list: a missing or unreadable part file gives a row marked "(file missing)" or "(unreadable)" instead of failing the whole list; CSV cells that start with = + - or @ are no longer run as formulas by spreadsheets. (#49)
- "Last step": a changed sketch dimension or parameter now shows up in the bar and the ghost, and the first step in the live demo marks only what it added. (#121)
- Findings keep their rule's link as a source when the knowledge catalog is not available (pip installs); a held Ctrl+Z no longer queues dozens of undos. (#120, #112)

## [0.1.0a21] - 2026-11-16

### Changed

- Built and tested with **SolidCraft 0.43.0** (was 0.41.0); `mechvane setup` fetches it. The new release adds view tabs, configurations, expressions in moves and sketch origins and signed files; designs open in both directions between 0.41 and 0.43. (#113)

### Fixed

- Undo and Redo by keyboard: pressing Ctrl+Z (or Ctrl+Y) again while the previous undo is still loading no longer gets lost; the presses run in order, and a press right after a step waits briefly for it to finish. (#112)
- Live demo: an Undo right after opening or previewing a feature dialog is no longer rolled back by that preview on slow computers; the in-browser kernel answers one request at a time, as the server does. (#112)
- Windows: the 3D view no longer stays empty when the temp folder has a short 8.3 name (for user names longer than eight characters); Mechvane now uses the long path, which SolidCraft requires. (#114)

## [0.1.0a20] - 2026-11-16

### Added

- **Model browser visibility:** toggle visibility of sketches, work features (planes, axes, points) and solid bodies via an eye button on each entry in the model tree, keyboard shortcut `V` on selection, or the "Visibility" context menu item (as in Autodesk Inventor). Hidden items appear dimmed in the browser tree and their visibility state is persisted directly in the SolidCraft document.
- **verify_view** MCP tool for visual inspection: returns a single 2×2 grid PNG showing Iso, Front, Top and Section views with view labels and bounding box dimensions in mm, supporting direct file saving via `path`.
- **Import STEP: split into parts (assembly)**: import multi-body STEP files as an assembly with individual part files for each body (`<name>_<body_name>.solidcraft`) placed at their original locations, with the first part grounded. Available via MCP tool `import_step(..., split=True)` and in the workspace via a "Split into parts (assembly)" checkbox in File → Import STEP… dialog.
- **Sketch window selection:** dragging a box in sketch mode when no tool is active selects curves, following SolidCraft and Inventor. Dragging left-to-right selects only elements wholly enclosed (window selection, solid blue border); dragging right-to-left selects everything touched or crossed (crossing selection, dashed green border). Shift adds to the selection, Ctrl removes elements. Delete and constraint tools apply to the selected elements.
- **Edit centred holes**: holes placed with "Middle of face" (centred between straight edges or concentric on circular faces) can now be edited via double-click in the model browser (diameter, thread, counterbore/countersink, depth/through all); the sketch and centring constraints are preserved, and position fields are replaced by a fixed "centred on face" notice (#72).
- **Sketch dimensions in parameter panel**: sketch dimensions (including named dimensions like `b = 40`) appear in the parameter panel grouped under their sketch heading with named dimensions first, and can be changed like feature parameters (#73).
- **Model browser inline rename (F2)**: select a feature or sketch in the model tree, then press F2, click slowly, or choose "Rename" in the context menu to edit its name inline. Enter accepts, Esc cancels; empty names and duplicates are rejected with an explanation in the status bar. The rename updates the tree, dialogs, and parameters as a single undo step. Also available to agents via MCP tool `rename_feature`.
- **Keyboard shortcut `R` outside sketcher**: opens the Revolve dialog directly, matching `E` for Extrude (in the sketcher, `R` remains the rectangle tool).
- **Hole dialog ("Middle of face")**: places a hole concentric to the largest circular edge on circular
  planar faces (cylinder end faces, flanges, rings) and keeps it centred when the face diameter changes.
- **Errors name the spot**: when SolidCraft rejects a step in a part, Mechvane now says where: the edge or
  face the step was aimed at, the feature in the way with its distance and point, and the largest size that
  fits, for example "Chamfer C1 (5.5 mm) on the edge of Plate between +z and -y at [30, 0, 10] has Hole1
  (bore) 5 mm away at [8, 5, 10]. Largest size that fits: 4.913 mm." A hole position off the part names the
  nearest face, a pick that misses names the nearest edge. The fillet, chamfer and hole dialogs show the
  same sentence.
- **A later feature that breaks is reported**: when a change (moving a hole, changing a parameter) makes a
  feature further down fail, `run` lists it in `feature_errors` with the place and the reason, and keeps
  reminding you while it still fails.
- **More SolidCraft errors explained**: 35 further SolidCraft 0.30.1 error messages now come with a plain
  explanation and a hint, for you and your agent (offset and shell, sketches, extrude, revolve, loft, sweep,
  holes, patterns, planes, parameters and STEP import).
- **File → Open folder…** in its own dialog to switch project folders directly from the workspace. Lists
  drives and home, subfolders per click with their .solidcraft and STEP file counts, and up to 5 recently
  used folders at the top. Open switches the project folder, closing open documents and saving unsaved changes.
- **File → Import STEP…** gets a **Browse…** button to pick STEP and IGES files from outside the project
  folder using the same folder dialog, importing them into the project.
- More design rules per manufacturing process in `check_design`: for FDM 3D printing horizontal-axis holes (teardrop profile or support suggestion) and heat-set insert hole geometry (ruthex RX series Vorloch diameter and blind hole depth); for CNC milling pocket inside corner radius vs. cutter radius, twist drill hole depth-to-diameter ratio, and undercut notices. All rule thresholds and sources are loaded from the open knowledge catalog.
- Creating a 2D sketch on a planar body face now automatically projects the face's outer boundary edges and inner hole loops into the sketch as linked reference geometry (purple, fixed, snappable and dimensionable, updated when the model changes, undone in one step with sketch creation), with a setting (`/api/sketch/auto_project` and the "Project edges" checkbox in the sketch plane bar) to turn it off (#68).
- Assemble tab: **Constrain** adds SolidCraft's assembly constraints by hand (mate, flush, distance, concentric, insert, parallel, perpendicular, angle, tangent, point on axis) between faces picked in the view, editable from the model browser, which names the rule. Mechvane follows them like joints: Update Links checks them and repairs them by their rule. Your agent gets the same as the MCP tools `add_constraint` and `edit_constraint` (#88).
- Assemble tab: **Place Standard Part** places a screw, nut, washer, heat-set insert or ball bearing from Mechvane's norm tables (norm, size, preferred length); the parametric part file is made in the project folder once and reused (#88).
- Place and Update Links buttons in the Assemble ribbon tab to manually insert linked components and run link/joint checks (with Repair) via SolidCraft. (#89)
- Assemble tab: interactive Joint dialog (`#btn-joint`) for creating and editing assembly joints (`rigid`, `revolute`, `slider`, `cylindrical`, `ball`) by picking faces or origin planes/axes on two components (#93).
- Web UI endpoints `/api/assembly/context`, `POST /api/assembly/joint`, and `POST /api/assembly/joint/edit` backed by `mechvane.modeling.add_joint` / `edit_joint` and `links.record` on the shared undo list.
- Assemble tab: interactive Bolted Connection dialog (hole/face picking, screw/washer/nut selection from standard parts, live 3D fastener preview, list/edit/delete of existing bolted connections with shared Undo/Redo). (#94)

### Changed

- Deleting a feature with a consumed sketch in the model browser now asks "Delete the sketch too?" with a pre-selected "Delete consumed sketch" checkbox (Inventor style, GUID-983D8293). Unchecking it retains the consumed sketch as an unconsumed sketch in the tree and in the 3D view. Undo (Ctrl+Z) restores both the feature and the sketch in a single step.
- Clicking a face in the view selects it without switching on a tool first, as in SolidCraft and Inventor; a
  click beside the part clears the selection, dragging still turns the view. Then tell your agent what to do.
- Revolve: pick the profiles to revolve and the revolve axis (a sketch line, a model edge or an origin axis X/Y/Z) by
  clicking in the view, with two selection fields (`Profile` and `Axis`, switched by clicking a field or pressing
  `Tab`), as in SolidCraft and Inventor. Editing a revolve shows both the picked profiles and the axis again.
- Built and tested with **SolidCraft 0.41.0** (was 0.30.1); `mechvane setup` fetches it. SolidCraft 0.40 and later round and chamfer more edges than before and no longer notches a wall with a countersink, so some design checks that fired on 0.30 no longer have anything to report. Files saved by SolidCraft 0.41 do not open in 0.40 or older. (#91)

### Fixed

- UI server: checks the Host and Origin headers and requires Content-Type application/json for requests that change state (protection against DNS rebinding and CSRF, #62).
- Sketch Trim (T): trimming a loose end (a line with only one intersection) now reliably trims or removes the piece up to the intersection, even when clicked near its endpoint or over a constraint glyph.
- Create 2D Sketch (S): flat faces on the 3D model are now highlighted with a fill and outline on hover, matching the origin work planes.
- Extrude profile preview: sketch profile curves with projected edges are chained topologically, eliminating the bright diagonal line across the face.
- Ribbon tabs on Windows: fixed vertical subpixel overflow that caused classic Windows scrollbars with arrows to clip the workspace tabs after loading.
- Update Links no longer fails as a whole when one linked part has a failing feature (SolidCraft 0.40 refuses to read such a part): the other links are updated, the part is named in the warnings (`link_blocked`, with the failing feature) and keeps its old bodies. Joints on that part are not repaired against stale geometry.
- Error location works with the full-circle hole rims of SolidCraft 0.40 (nearest face, edge radius), and the explanation covers the new wording for a fillet that is too large.
- Edit Hole: changing a hole that was placed without edge references (for example the hole in the demo bracket and the live demo) no longer fails with "invalid type: integer, expected a string"; the dialog now sends no references as an empty list. (#111)

## [0.1.0a19] - 2026-11-06

### Fixed

- In a project folder (as the Start menu shortcut opens Mechvane) 0.1.0a18 opened no document: the File menu's
  section title it looked for was gone. Fixed, and the click tests now cover folder mode.
- Opening Mechvane a second time while an app window was open left Python and SolidCraft running after all windows
  were closed. It now ends with its window too.

### Changed

- The 3D view uses a parallel (orthographic) projection, and Home shows the part isometrically. Standard views
  (front, top, right, back, left, bottom) in the View tab, oriented as in SolidCraft.
- Extrude: click the profiles to extrude in the view; they light up when picked. A sketch with one closed region
  has it picked for you, a sketch with several waits for your choice instead of taking them all.
- The **Origin** shows in the view as in SolidCraft: the three planes, the axes and the centre point, sized to the
  view. Hide or show the Origin or each item with the eye in the model browser; right-click a plane to create a
  sketch on it. Create 2D Sketch lets you click an origin plane directly, hidden ones come back while it waits.
- Sketches nothing uses yet stay visible in the model, and Home and Zoom All take them in.

## [0.1.0a18] - 2026-11-06

### Added

- **Sketch environment** in the web UI, as in Inventor and Fusion: Create 2D Sketch (S) on an origin plane or a
  flat face opens the Sketch tab and turns the view onto the plane. Draw lines (L, in a chain), rectangles (R) and
  circles (C) with a rubber band; points snap to end points, midpoints, the origin, horizontal and vertical
  (hold Ctrl to place freely). Type a length, angle, width, height or diameter in the boxes at the cursor (Tab moves
  on, Enter places): it becomes a sketch dimension. Ctrl+Z undoes one step inside the sketch; Finish Sketch (or Enter)
  makes the whole sketch one step on the Undo list. Double-click a sketch in the model browser to edit it.
- **Dimension tool** (D) in the sketch: click a line, a circle or two points, then where the value goes, and type
  it (or `name = expression` to make it a named parameter). Dimensions show on the geometry; double-click one to
  change it. The status bar counts the degrees of freedom left, and fully defined geometry changes colour.
- **Constraints and arcs** in the sketch: Horizontal, Vertical, Parallel, Perpendicular, Tangent and Equal from the
  ribbon, shown as small symbols beside the geometry; three-point arcs (A). With no tool active, click curves,
  points, symbols or dimensions to select them (Shift adds) and press Delete to remove them.
- **Import STEP:** File → Import STEP… (and the `import_step` MCP tool for your agent) turns a STEP, IGES, FreeCAD
  or Rhino file in the project folder into a part, a fixed body without history, to insert a bought-in part into an
  assembly or to measure and check someone else's part.
- **Trim, Extend, Offset and Project Geometry** in the sketch (T, O, P): trim the piece of a curve between crossings,
  offset a chain by a typed distance, and bring model edges into the sketch so it follows the part. Coincident and
  Fix join the constraint tools; fixed curves show an anchor, and conflicts show in the status bar.
- The **live demo** sketches too: the same sketch environment runs on SolidCraft in your browser.
- In the Hole dialog, holes can be positioned by distances from one or two straight edges of the face (Inventor style).
- **Profile** in the Extrude and Revolve dialogs: when a sketch has several closed regions, extrude or revolve all
  of them or just one, listed with its area and holes; editing the feature shows the choice again.
- **Middle of face** in the Hole dialog: the hole sits in the middle of the clicked face and stays there when the
  part gets longer, wider or thicker (a sketch tied to two opposite edges of the face).
- **`part_end` MCP tool to roll back before a feature.** Your agent can move the end-of-part marker before a
  failing or target feature to inspect volume and bounding box or make repairs, and return to the end of the history
  afterwards (`part_end(document, before="<Feature>")` and `part_end(document)`). While rolled back, `run` says
  which features are suppressed.

### Changed

- Built and tested with **SolidCraft 0.30.1** (was 0.25.1); `mechvane setup` fetches it. Designs saved by
  SolidCraft 0.30 use file format 47 and no longer open in SolidCraft 0.29 or older.
- Create 2D Sketch no longer asks for rectangles and circles in a dialog and no longer jumps to Extrude; draw in the
  sketch environment, then extrude as its own step.
- Your agent keeps your design intent: when you ask for a hole in the middle of a face, 10 mm from an edge, flush,
  concentric, equal or symmetric, it builds that as sketch constraints on the part's edges instead of fixed
  coordinates, so the hole stays in the middle when the part gets wider.
- Clear explanations and hints for SolidCraft errors are now returned across all MCP tools (such as add_joint,
  edit_joint, insert_part, standard_part, bolted_connection) and in the feature dialogs of the web UI (/api/feature).
- The session log also records which model your agent's session runs on, as a first step towards choosing the
  model by how demanding a request is.

### Fixed

- Closing the Mechvane app window now also stops Mechvane on Windows. Chrome keeps running in the background after
  its last window closes, so Mechvane went on running unseen; it now notices when the page goes away (a reload does
  not count) and also ends the browser process of its own window.

## [0.1.0a17] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Added

- **Session log for test sessions.** `mechvane ui` writes what happens to `logs/<date>.jsonl` in Mechvane's cache
  folder (on Windows `%LOCALAPPDATA%\mechvane\logs`): the requests of the workspace with their errors, the clicks,
  dialogs and status line in the browser, JavaScript errors, and every tool call of your agent with the reason when
  it was declined. It stays on your computer; logs older than 14 days are removed. This makes problems you report
  quick to trace.
- Messages in the agent chat can come from a developer helping with a test session (marked "Developer"); your agent
  answers them about what it did.

## [0.1.0a16] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Changed

- **Your agent may delete features, sketch curves, joints and bolted connections** while it works on the model.
  It was refused before because the chat could not ask you yet, which stopped ordinary edits such as redrawing a
  sketch line. Every turn of your agent can be undone as a whole. Reading, writing or removing files stays blocked.

### Fixed

- Sketch shapes at negative positions (for example a rectangle at X -20) were refused; they are placed there now.
- The value fields of the dialogs no longer ask for a number keyboard, which hid the minus sign on some touch
  keyboards and kept you from typing expressions such as `t/2`.

## [0.1.0a15] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Added

- **Sketches in the Mechvane workspace (first step).** Click **Create 2D Sketch** (or press S), choose the XY, XZ
  or YZ plane or click a flat face; the view turns onto it. Draw rectangles and circles with two clicks or type
  position and size; they are fully dimensioned, so every size is a parameter. OK goes straight on to Extrude with
  the new sketch, so a part can now be built from scratch in Mechvane: new part, sketch, extrude, hole, fillet.
  Also in the live demo. Lines, arcs and free constraints come next.

## [0.1.0a14] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Added

- **The feature dialogs work in the live demo.** On mechvane.dev, Fillet, Chamfer, Hole, the patterns, Mirror,
  Extrude and Revolve, editing and deleting from the model browser, and Undo and Redo now run right in your browser:
  the first dialog starts SolidCraft in the page (about 50 MB the first time), the design check runs again after
  every step, and the example stays in your browser.

## [0.1.0a13] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Added

- **Fillet and Chamfer in the Mechvane workspace (ADR 0005, stage 2).** Click **Fillet** (or press F) or
  **Chamfer**, pick edges in the 3D view, type a size: a preview shows the result and the volume change while you
  type, and when a size does not fit you see SolidCraft's own words, usually with the largest size that fits.
  OK adds the feature to the model browser. A hole's edge is one pick, even where SolidCraft splits the hole in
  two halves.
- **Hole in the Mechvane workspace.** Click **Hole** (or press H), click the face where it goes and choose a
  clearance hole for a screw (ISO 273, close, normal or loose fit), a tapped thread (DIN 336 tap drill) or a
  diameter, simple, counterbored (DIN 974-1) or countersunk (DIN 74), through all or to a depth. The sizes come
  from Mechvane's tables and the dialog names them; X, Y and Z can be typed. Double-click a hole to change it.
- **Extrude and Revolve in the workspace** (press E for Extrude) for a sketch that is already in the part, for
  example one your agent drew or one from the expert mode: join, cut, new body or intersect, either direction,
  symmetric or through all, and revolve about X, Y, Z or a clicked edge. Double-click an extrusion or revolution
  to change it, also the first one of the part.
- **Rectangular Pattern, Circular Pattern and Mirror in the workspace.** Click the features to copy in the model
  browser, then choose the direction, axis or plane: X, Y, Z (or XY, XZ, YZ), or click an edge (a hole's edge gives
  its axis) or a flat face in the 3D view. Double-click a pattern or mirror to change it.
- **Edit and delete features from the model browser.** Double-click a fillet or chamfer to open it again with its
  edges and size; like in Inventor the model is shown as it was before the feature, so you can pick the edges it
  rounded off. Right-click a feature for Edit and Delete, or select it and press Delete; when later features fail
  after a delete, the status bar names them and Ctrl+Z brings everything back.
- **Undo and Redo next to the File menu (Ctrl+Z, Ctrl+Y).** One list for your own steps (feature dialogs and
  the parameter form) and your agent's turns, and your agent hears about the steps you made by hand.

### Fixed

- Redo after undoing several steps now puts back the step undone last, and a new step after an undo no longer
  leaves a Redo that would throw the new step away.

## [0.1.0a12] - 2026-11-02

Built and tested with SolidCraft 0.25.1.

### Added

- **State delta and warnings after modelling steps in run (ADR 0001, ROADMAP v0.1).** `run` returns `delta`
  for parts with bounding box, centre of mass, volume, mass (when a material is assigned), number of bodies,
  and warnings when a feature has no effect, splits the part into multiple bodies, or causes a large jump.

- **Clear SolidCraft error messages for agent and user (stage 1).** Common SolidCraft and geometric
  kernel modeling errors (such as intersecting shells, blend too large, zero distance or angle,
  hole not on face, self-combine, unit-less pattern count) are translated in `server.run` into clear
  explanations and actionable hints (`mechvane/sc_errors.py`), re-raised alongside the original error
  while preserving rollbacks.

- **The live demo checks your changes.** When you edit a part in "Model by hand" on the live demo (mechvane.dev)
  and save (Ctrl+S), the design check runs again right in your browser (Pyodide, about 5 MB on first use) and
  updates the findings and verdict. Assembly checks in the demo stay precomputed.

### Changed

- **Through-hole bolted connections drill "through all" instead of a fixed depth.** Clearance holes,
  counterbores, and countersinks for through connections now adapt parametrically when plate thickness changes
  (e.g. via parameters), avoiding shallow blind hole warnings in `check_design`. Blind holes and threaded inserts
  retain their intentional engagement depth.
- **Pre-drilling collision check in bolted connections.** `bolted_connection` and `preview_bolted_connection`
  check for solid interferences between the bolted parts before modifying any files. If parts penetrate each other
  (clamping faces that only touch remain valid), a clear error reports the colliding parts, overlap center point,
  bounding box, volume, and guidance on how to adjust parts, leaving all files completely unchanged.
- **Mechvane workspace in the layout of Inventor (ADR 0005, stage 1).** The Check page is now the Mechvane
  workspace: a ribbon with **File** menu (open/new from the folder, **Open in SolidCraft (expert mode)**,
  **Request a feature**, **Quit**) and tabs **3D Model**, **Sketch**, **Inspect**, **Assemble** and **View**;
  a **Model** browser on the left with **Origin**, **End of Part** and **Parameters** below it; a 3D view in
  the centre with live coordinate axes and **Home view (F6)**; a right panel with **Properties**, collapsible
  **Design check** and **Agent** chat (with the microphone button next to the input); resizable side panels;
  and a bottom status bar with the SolidCraft core version and check verdict badge.
- **The first part of an assembly is grounded, like in Inventor.** `insert_part` grounds the first part or
  subassembly you place in an empty assembly, so the next joint moves the new part and not the base. Pass
  `grounded` to decide yourself.
- **File → New part… opens Mechvane's own dialog** instead of the browser's prompt. It suggests a free name,
  shows the file it will create, and tells you right there when the name is already taken.

### Fixed

- Windows with an NVIDIA or AMD graphics card: SolidCraft no longer crashes while Mechvane builds a socket head
  screw (for example in `mechvane ui --demo`). DirectX 12 is now only chosen on Intel-only graphics, where
  Vulkan crashes; everywhere else SolidCraft's default stays. A `WGPU_BACKEND` you set still wins.

## [0.1.0a11] - 2026-10-31

Built and tested with SolidCraft 0.25.1.

### Changed

- **Profile and material are saved with the part.** What you choose on the Check page is stored in the part
  file, so another browser, your agent and `check_design` use the same choice. `check_design` takes
  `remember=True` to save a profile and material too; a material given in the call still wins.
- **Measuring on touch screens.** While measuring or selecting, one finger picks instead of turning the
  view (two fingers still pan and zoom), and a finger or stylus may land a little further from an edge.

### Fixed

- A circle measured against a straight edge or a point now reads "from the circle centre", not "circle centres";
  against a straight edge it also gives the gap from the centre to the edge line.
- The profile and material choice is hidden while an assembly is open; before, it looked changeable but was not saved.
- `check_design` no longer reports a counterbored through hole (as `bolted_connection` drills it) as a short
  blind hole, and checks its edge distance by the bore, not the counterbore.
- `check_design` on a part without bodies is a warning instead of OK, and so is the Check page badge.
- Distances to a straight edge are measured from the clicked spot on the edge, not from the face next to it.
- A folder without parts shows "Nothing open yet" instead of loading forever.

## [0.1.0a10] - 2026-10-30

Built and tested with SolidCraft 0.25.1.

### Added

- **Measure edges** in the 3D view of the Check page: click near an edge for its length and direction, a
  circle's diameter, centre and axis, or an arc's radius and angle. A hole that SolidCraft splits into two
  half faces reads as one full circle. Two edges give their angle or gap, two circles their centre distance
  or "Coaxial", an edge and a face their angle or gap.

### Changed

- "Model by hand" now uses the same chat code as the Check page; nothing changes in how it works.
- Logo example: the M's rounded corners and chamfers are light grey like its sides, the welds round its corners
  bare metal.

## [0.1.0a9] - 2026-10-29

Built and tested with SolidCraft 0.25.1.

### Added

- **Chat with your agent on the Check page**, below the findings: pick faces with the new **Select** tool in the
  3D view and say (hold the microphone) or type what to do; the same turns, Undo and Redo as in "Model by
  hand". Not in the live demo.
- `AGENTS.md` for coding agents that contribute to Mechvane; the MCP server's instructions now mention
  `bolted_connection`, `check_design` with a material and `export_gltf`.

## [0.1.0a8] - 2026-10-29

Built and tested with SolidCraft 0.25.1.

### Added

- **Material library for SolidCraft** (`katalog/werkstoffe.solidcraft-library.json`): the 28 catalog
  materials (structural, free-cutting and stainless steels, aluminium alloys and casting, cast iron, copper,
  brass, POM, PA6, PA6-GF30, PC, PA12, and the 3D-printing materials PLA, PETG, ASA, TPU, PA-CF), each with density, a matching look and an engineering card (stiffness, strength, thermal
  values) that names the source of every value. Assign e.g. "EN AW-6082 T6" instead of a generic
  "Aluminum"; mass and the thread-depth check then use it. Rebuild with `tools/katalog_to_solidcraft.py`.
- **Example: the Mechvane logo as a real assembly** (`docs/examples/logo_showcase/`): welded steel M on a
  back plate, the V in brass and copper on spacers, fastened with countersunk screws. Comes with Blender
  scenes (angled and top view) and the same model as glTF with its materials.
- `export_gltf(document, path)`: writes a part or assembly as glTF 2.0 for Blender, three.js and other
  viewers, one mesh per body with sharp edges and the body's look (colour, metallic, roughness, IOR) taken
  from its SolidCraft appearance or material; faces with their own appearance keep it, and assemblies take
  the looks from their part files.
- Tools to take a model to Blender: `tools/logo_to_gltf.py` writes glTF 2.0 with clearcoat and anisotropy
  from a set of OpenPBR parameters, `tools/render_logo_blender.py` renders it with Cycles.

### Fixed

- Chat with your agent (tested with Claude Code on Windows): after Undo, Redo or Stop the agent is told with
  the next message, so it no longer offers to redo what you just undid; Undo only writes back the files the
  turn changed (other files keep their timestamps); a failed tool call shows its error text in the chat.
- Spoken requests: lowercase "m six"/"m6" become M6, "two and a half" and decimals with "ein Komma" are read,
  percent, diameter (Ø) and model names with a digit are recognised; "Phase" only becomes "Fase" (chamfer) where a
  size or an edge is mentioned. 44 spoken test sentences guard this.
- `bolted_connection` drilled at a wrong height ("position … is not on a face") when there was a gap or a
  spacer between the plates and the lower part had a chamfer: the extended plane of the chamfer counted as
  a hit. The cause: a chamfer's face name contains "|", which also separates the two faces in an edge
  name, so the chamfer's edges were not found. Bolted connections and design rules now match edges to such
  faces correctly; hits also have to lie within their body.

## [0.1.0a7] - 2026-10-29

Built and tested with SolidCraft 0.25.1.

### Added

- **Parameters** on the Check page, under the model tree: change user parameters (and, folded away,
  feature dimensions) by typing a new value or expression and pressing Enter. Several changes are
  applied together; a bad expression changes nothing and says why. The file is saved and the view
  reloads.
- **Measure** in the 3D view of the Check page: click two points for the distance and ΔX/ΔY/ΔZ; on
  two flat faces it also gives the gap between parallel faces or the angle between them, on two holes or
  shafts the distance between their axes. One click shows the face's area, on a hole or shaft its
  diameter and axis. Works in the live demo as well.
- `check_design` takes a `material` (steel, cast_iron, alu, alu_wrought, brass, ...): the thread
  engagement depth then follows the same table as `bolted_connection` (e.g. 1.0 × d in steel,
  2.0 × d in soft aluminium) instead of a flat 1.5 × d. Values without a checked source say so.
  Without it, the material assigned to the part's bodies in SolidCraft is used.
- The Check page lets you choose the manufacturing profile and the material for the design rules
  (remembered per document in this browser).
- **Section** in the 3D view: cut the model along X, Y or Z with a slider, the cut surface shown in
  colour. Esc leaves either tool.
- The header says whether Mechvane keeps running: "Closing this window quits Mechvane" in its own
  app window. In a browser tab, where closing does not stop it, a **Quit** button ends Mechvane.
- Knowledge catalog: first 16 materials (structural and stainless steels, aluminium alloys, grey cast
  iron, brass, POM, PA6, PLA, PETG) with density, stiffness, strength, hardness and thermal values,
  every value with its source and quotation.
- A public roadmap at a glance: https://mechvane.dev/roadmap/

## [0.1.0a6] - 2026-10-29

### Fixed

- **Moving a project folder** (or copying it to another computer) no longer breaks assemblies:
  joints, subassemblies and bolted connections stored the full path of each part file, so after a
  move every joint reported `file_missing`. Part files are now stored relative to the assembly.
  Assemblies saved by earlier versions find their parts by name in their own folder.
- An empty project folder (the first start from the start menu entry) showed "Connection lost".
  The Check page now says how to make the first part and opens it as soon as it exists.
- The Check page showed an error for a new part that has no bodies yet; it now shows it empty.
- Clicking the start menu entry again started another Mechvane each time. A second `mechvane ui` for
  the same file or folder now opens a window on the one already running.
- Bolted connections on a face split with `solid.split_face` no longer report their anchor as lost
  (SolidCraft 0.25 names the pieces `F2:top#[…]`); the piece under the fastener is used.

## [0.1.0a5] - 2026-10-29

### Fixed

- **Windows with Intel graphics:** saving any part with a curved face (a hole, a cylinder, every
  standard part) crashed SolidCraft with `0xC0000005`, so `mechvane ui --demo` did not start. Saving
  renders through wgpu, and Intel's Vulkan driver crashes there. Mechvane now starts SolidCraft with
  DirectX 12 on Windows; set `WGPU_BACKEND` yourself to choose another backend
  ([SolidCraft #5589](https://github.com/tangency-labs/solidcraft/issues/5589)).
- Windows: the web UI put its scratch folder under `/tmp`, which doesn't exist there, so `mechvane ui`
  failed to start. It now uses the system's temp folder.
- `mechvane ui --demo` after a first start that broke off (for example the crash above): the
  example models are built again from scratch instead of failing on the files left behind.
- `mechvane ui` on a folder (and `--demo`): the Check page stayed empty because no document was open.
  It now lists the folder's documents and opens the one in `?doc=`, else the first assembly.
- Windows installation guide: PowerShell needs `&` before commands that start with `$HOME`.

## [0.1.0a4] - 2026-10-28

You and your agent on the same model: the web UI now has a chat with your own AI agent, and Mechvane
opens in a window of its own.

### Added

- **Agent chat in "Model by hand".** Talk to your own coding agent (Claude Code through the
  [Agent Client Protocol](https://agentclientprotocol.com) adapter `claude-agent-acp`) next to the model.
  Each message is one turn on your files: the app saves first, the agent works through the Mechvane
  tools only, and the app reloads with the camera where it was. **Stop** and errors put the files back
  as they were; **Undo** and **Redo** take back or restore a whole turn. Deleting, file commands and the
  agent's own shell and file tools are declined.
- **Selection for the agent.** What you select in the model goes with your message in Mechvane's names:
  the face and the feature that made it, where you clicked ("here") and the face's centre ("in the
  middle"). In an assembly the face is named in its part file.
- **Speech input (first version).** Hold the microphone button and speak (German, Chrome and Edge).
  Mechvane cleans up what was heard in code: "eins mal fünfundvierzig Grad" becomes "1 × 45°",
  "Em sechs" becomes "M6", and names in your model are recognised. You check the text before sending.
- **Own app window.** `mechvane ui` opens Mechvane in an app window (Chrome, Edge, Chromium or Brave),
  and closing the window stops Mechvane. `--browser` opens a tab instead.
- **Start menu entry.** `mechvane shortcut [folder]` adds "Mechvane" to the Windows start menu or the
  Linux application menu, with the Mechvane icon.
- **Request a feature.** A button in the web UI opens a prefilled GitHub issue for a feature, module,
  standard part, design rule or bug. Nothing is sent until you submit it on GitHub.
- Logo, favicon and a dark theme as the default look of the web UI.
- `GET /api/about` with the Mechvane and SolidCraft versions.

### Changed

- **SolidCraft 0.25.1** (was 0.21.0). Designs saved now use SolidCraft's file format 41 and don't open
  in SolidCraft 0.24 or older. Joints no longer move to a different hole of the same size when a part
  gains one earlier in its history (SolidCraft #3330, fixed upstream); `update_links` keeps checking.
- Mechvane starts its SolidCraft sessions with `--headless`, so they never join a SolidCraft app you
  have open.
- A part inserted into an assembly stays free unless you ask for it to be grounded, as before
  (SolidCraft 0.25 grounds the first part on its own).
- A document whose file changed on disk (saved by hand in the web UI, for example) is read again before
  the next tool call; with unsaved changes in the session you get an error instead of a silent overwrite.
- When the port is taken, `mechvane ui` uses a free one.

## [0.1.0a3] - 2026-10-28

### Fixed

- Design check: the edge distance from a hole to a cylindrical outer face is measured from the hole's
  centre; coaxial holes are checked one by one, each thread matched to its own hole.
- Standard parts: a part that fails to build no longer leaves a file behind (an existing file kept with
  `overwrite=True` stays); DIN 625 ball bearings get their edge chamfers.
- Bolted connections: countersunk screws sit at the right depth and point the right way; a hole
  pattern follows an anchor part that was rotated.
- Mechvane removes the empty scratch folders that `solidcraft-cli mcp` leaves behind (SolidCraft
  #7836) and its own browser profile for screenshots.

## [0.1.0a2] - 2026-10-27

### Added

- Standard parts: hexagon head bolts ISO 4017, M3 to M10.
- Design check: choose the build direction for printability (`build_direction`).

### Changed

- The web UI ships three.js with the package, so it works offline.

### Fixed

- Windows: the SolidCraft CLI pipe uses UTF-8, the UI server no longer shares its port with a second
  server, and `python -m mechvane setup|ui|mcp` works where the `mechvane` command is not on the PATH.

## [0.1.0a1] - 2026-10-27

First alpha on PyPI, built on SolidCraft 0.21.0.

### Added

- `pip install mechvane`, then `mechvane setup` downloads the pinned SolidCraft CLI and web app for
  your platform and checks their SHA256.
- MCP server for agents (`mechvane mcp`): separate part and assembly files, sketches owned by their
  feature, a model browser in the classic tree style, joints across files with checking and repair
  (`add_joint`, `update_links`), standard parts (screws, nuts, washers, ball bearings), a bolted
  connection assistant with patterns, `check_design` with design rules, ISO 286 fits and a catalogue of
  sourced standard values.
- Web UI (`mechvane ui`): 3D view, model browser and findings with face highlighting, and "Model by
  hand" with the SolidCraft web app embedded; Mechvane checks every save again.

[0.1.0a11]: https://github.com/mechvane/mechvane/compare/v0.1.0a10...v0.1.0a11
[0.1.0a10]: https://github.com/mechvane/mechvane/compare/v0.1.0a9...v0.1.0a10
[0.1.0a9]: https://github.com/mechvane/mechvane/compare/v0.1.0a8...v0.1.0a9
[0.1.0a8]: https://github.com/mechvane/mechvane/compare/v0.1.0a7...v0.1.0a8
[0.1.0a7]: https://github.com/mechvane/mechvane/compare/v0.1.0a6...v0.1.0a7
[0.1.0a6]: https://github.com/mechvane/mechvane/compare/v0.1.0a5...v0.1.0a6
[0.1.0a5]: https://github.com/mechvane/mechvane/compare/v0.1.0a4...v0.1.0a5
[0.1.0a4]: https://github.com/mechvane/mechvane/compare/v0.1.0a3...v0.1.0a4
[0.1.0a3]: https://github.com/mechvane/mechvane/compare/v0.1.0a2...v0.1.0a3
[0.1.0a2]: https://github.com/mechvane/mechvane/releases/tag/v0.1.0a2
[0.1.0a1]: https://pypi.org/project/mechvane/0.1.0a1/
