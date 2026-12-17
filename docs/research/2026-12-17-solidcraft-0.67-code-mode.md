# SolidCraft 0.67.0: Code-Modus (`run_script`)

Stand 2026-12-17. Quellen: Release-Notes v0.67.0 (2026-12-17), in der CLI eingebauter Leitfaden
`solidcraft-cli skill solidcraft-modeling code-mode.md`, eigene Läufe mit `solidcraft-cli` 0.67.0 (`build/canary/0.67.0`).
Alles hier ist selbst gemessen oder wörtlich aus dem Leitfaden, soweit nicht als Einschätzung gekennzeichnet.

## Was es ist
- Neues MCP-Werkzeug **`run_script {source, document?, dry_run?, allow_invalid?, deltas?, report?, rollback?}`**: ein
  TypeScript-Programm (Typen werden nur entfernt, nicht geprüft) läuft in einem Sandbox in SolidCraft (QuickJS-NG): keine Dateien,
  kein Netz, keine Uhr, kein `Math.random`, `import` und `export … from` werden abgelehnt. Jeder Befehl ist eine typisierte
  Funktion (`solid.box({…})`), Rückgabe ist das Ergebnis des Befehls, ein Fehler wirft `CommandError`, der letzte Ausdruck ist der `value`.
- **Geprüfte Schritte:** zweites Argument jedes Befehls `{expect: {bodies, volume_mm3, tol, …}}`, dazu `expect({…})` und `check(ok, "was")`.
  Der Lauf stoppt am ersten falschen Schritt (Befehlsfehler, nicht gehaltene Erwartung, Schritt macht das Design ungültig) und meldet Zeile,
  Spalte und `failed_step`. Das Ergebnis führt jeden Schritt mit `delta` (Körper hinzu/weg/geändert, Volumen).
- **`dry_run: true`** führt alle Schritte aus, misst, gibt die Deltas zurück und stellt das Design wieder her (verweigert Dateibefehle).
  Ein fehlgeschlagener Lauf hinterlässt nichts.
- **Typen:** `engine.script_types {commands: ["solid", …]}` liefert die `.d.ts` aus der Befehlsregistrierung (neuer Befehl in 0.67).
- **Grenzen:** 32-Bit-Windows und FreeBSD haben keine TypeScript-Laufzeit (`run_script` meldet „not available“).
  Zeit- und Tiefenlimit (`type: "limit"`/`"cancelled"`, nichts bleibt zurück).

## Eigene Messung (Container, CLI 0.67.0, headless)
- Das Plattenbeispiel aus dem Leitfaden (4 Parameter, Skizze, Extrusion, Fillets, Bohrungspunkte, Senkbohrung, Rechteckmuster,
  Lochprüfung) lief als **ein** `run_script`-Aufruf mit 14 Befehlen und 4 Lesezugriffen in **0,15 s**, `ok: true`, Volumen und Lochzahl wie erwartet.
- `dry_run` mit `parameters.change L=120 mm` lieferte Volumen 35335,17 mm³ und die Lochpositionen, `rolled_back: true`, danach stand
  das Design wieder bei L = 80.
- **Über Mechvane erreichbar:** `Session.tool("run_script", …)` geht durch (die Mechvane-Session reicht MCP-Werkzeuge der CLI durch).
  Mechvane selbst bietet kein Werkzeug dafür an; sein `run` (`mechvane/server.py`) kapselt `modeling.run_commands`.
- **Prüfungen auf 0.67.0:** `tests/reference/check.py` 63 ok, `check_design_rules.py` grün, `tests/mechvane/check.py` 0 failure(s);
  Befehlsdifferenz 0.66 → 0.67: 9 neue (`engine.script_types`, `assembly.intended_contact.{add,list,remove}`,
  `parameters.group.{create,rename,delete,assign}`, `parts.hole_size`), 0 entfernt, 16 geändert, für Mechvane nur additiv
  (`file.export_step instance_suffix`, `parameters.list include_user_groups`).

## Einschätzung für Mechvane (nicht gemessen)
**Gewinn:** Ein Aufruf statt vieler (Token und Zeit), Erwartungen am Schritt (Volumen, Körperzahl) und Stopp am ersten Fehler passen zu
`konstrukteur` („messen, dann weiter“), `dry_run` ist eine Funktion, die Mechvane nicht hat (ausprobieren ohne Spuren), Schleifen und
Rechnung (Lochkreis, Muster) ohne Umwege.
**Risiken:**
1. **Absicht:** Skripte laden zu berechneten Koordinaten ein, der Leitfaden sagt selbst, die Zahlen einer Schleife blieben nach dem Lauf fest.
   Mechvanes Regel (Beziehung als Skizzen-Constraint, nicht als Koordinate) müsste in Skill und Werkzeugtext stehen.
2. **Umgehung:** `run_script` am Mechvane-Werkzeug vorbei würde die Nachbearbeitung von `run` (Skizzen vor das Feature, Delta und Warnungen,
   `feature_errors`, Fehlertexte „Where: …“ aus `sc_locate`, `_window_guard`, `_save_steps_guard`) auslassen. Ein eigenes Werkzeug
   `run_script(document, source, dry_run)` müsste dieselbe Hülle bekommen.
3. **Baugruppen:** rohe Gelenkbefehle sind in Mechvane verboten (`add_joint`, `update_links`); ein Skript könnte sie trotzdem aufrufen.
4. **Plattform:** Windows x86 und FreeBSD ohne TypeScript.
5. **Pin:** 0.67.0 ist der erste Stand mit `run_script`; die Mechvane-Prüfungen laufen darauf grün.
