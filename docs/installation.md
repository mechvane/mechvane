# Mechvane installieren (Windows & Linux)

Mechvane ist die Maschinenbau-Schicht auf [SolidCraft](https://github.com/tangency-labs/solidcraft) und arbeitet über MCP am offenen SolidCraft-Fenster. Von Hand modellierst du in der SolidCraft-App selbst *(die frühere Web-UI `mechvane ui` ist entfernt)*.

## 1. Voraussetzungen
- **Python ≥ 3.11** (Windows: `python`, Linux: `python3`) und **MCP-fähiger Agent** (z. B. Claude Code)
- **SolidCraft-App** in genau der Version, die deine Mechvane-Version festschreibt. `mechvane setup` (Schritt 3) nennt sie in der Zeile `SolidCraft CLI <version>: …`; führe Schritt 2 und 3 also zuerst aus und lade die App danach aus dem passenden [SolidCraft-Release](https://github.com/tangency-labs/solidcraft/releases) `v<version>`: Windows x64 `solidcraft-<version>-windows-x64-portable.zip` oder Installer `.msi`, Linux x86_64 `solidcraft-<version>-linux-x86_64.tar.gz` (die App ist `bin/solidcraft` darin) oder `.AppImage`. App und Kommandozeile nicht mischen: Nach einem Mechvane-Update `mechvane setup` erneut ausführen und die App auf dieselbe Version bringen. Windows mit reiner Intel-Grafik: siehe `WGPU_BACKEND` in Abschnitt 8.

## 2. Installation in einer venv (`pip install mechvane`)
Unter PowerShell steht `&` vor `$HOME`-Pfaden:

```powershell
# Windows (PowerShell)
python -m venv $HOME\mechvane-venv
& $HOME\mechvane-venv\Scripts\pip install mechvane
```

```sh
# Linux
python3 -m venv ~/mechvane-venv
~/mechvane-venv/bin/pip install mechvane
```

## 3. `mechvane setup`
Lädt `solidcraft-cli` in der festgeschriebenen Version (rund 190 bis 230 MB Download, entpackt rund 430 MB unter Linux) mit SHA256-Prüfung herunter. Das ist die Kommandozeile, mit der Mechvane ohne Fenster arbeitet. Die App aus Schritt 1 brauchst du für das Fenster. Beide müssen dieselbe Version haben. Danach testet `mechvane setup` mit `solidcraft-cli --version`, ob die CLI startet (Cache: Windows `%LOCALAPPDATA%\mechvane` bzw. `~/.cache/mechvane`, Linux `~/.cache/mechvane` bzw. `$XDG_CACHE_HOME/mechvane`; Suchreihenfolge: `$SOLIDCRAFT_CLI` → Cache → `PATH`):

```powershell
# Windows (PowerShell) – Fallback: & $HOME\mechvane-venv\Scripts\python -m mechvane setup
& $HOME\mechvane-venv\Scripts\mechvane setup
```

```sh
# Linux – Fallback: ~/mechvane-venv/bin/python -m mechvane setup
~/mechvane-venv/bin/mechvane setup
```

Am Ende steht `Ready. Next: connect your agent (mechvane mcp) and the SolidCraft app you have open, see docs/installation.md`.

## 4. Agent anbinden (`mechvane mcp`)
`mechvane mcp` startet den MCP-Server über `stdio` (`--workspace <Ordner>`, sonst `$MECHVANE_WORKSPACE`, sonst `./workspace`). Im Projektordner `.mcp.json` anlegen (Benutzername anpassen; JSON löst `~` nicht auf):

**Windows (`.mcp.json`):**

```json
{
  "mcpServers": {
    "mechvane": {
      "command": "C:\\Users\\<Benutzer>\\mechvane-venv\\Scripts\\mechvane.exe",
      "args": ["mcp", "--workspace", ".\\workspace"]
    }
  }
}
```

**Linux (`.mcp.json`):**

```json
{
  "mcpServers": {
    "mechvane": {
      "command": "/home/<benutzer>/mechvane-venv/bin/mechvane",
      "args": ["mcp", "--workspace", "./workspace"]
    }
  }
}
```

*(Alternativ `"command"` auf `Scripts\\python.exe` bzw. `bin/python` und `"args": ["-m", "mechvane", "mcp", "--workspace", "./workspace"]`.)*

## 5. Verbindung zum offenen Fenster (`connect_window`)
1. In SolidCraft **Settings > Assistant > Agents through MCP > Let AI agents connect** aktivieren (oder App mit `--control PORT` starten). Die App schreibt `<port>.token`, `<port>.pid` und `current.port` nach `%LOCALAPPDATA%\SolidCraft\control` (Windows) bzw. `~/.local/share/solidcraft/control` (`$XDG_DATA_HOME/solidcraft/control`, überschreibbar über `SOLIDCRAFT_CONTROL_DIR`).
2. Agent ruft `connect_window` auf (`address="auto"`, bei mehreren Fenstern `"127.0.0.1:PORT"`). Lesen (`measure`, `check_design`, `verify_view`, `find`, `browser`, `check_parameters`) und Modellieren (`run` nach Positivliste, ohne Datei-/Speicher-Schritte) wirken im aktiven Tab; gespeichert wird in SolidCraft (`Ctrl+S`), Baugruppen (`add_joint`, `bolted_connection`) brauchen Dateien im Workspace. Details: [docs/mechvane-mcp.md](mechvane-mcp.md).

## 6. Erster Test: einen Flansch bauen lassen
1. SolidCraft mit leerem Design öffnen (**Let AI agents connect** aktiv) und Claude Code im Ordner mit `.mcp.json` starten:
   > Verbinde dich per `connect_window` mit dem offenen SolidCraft-Fenster und baue einen Flansch (Platte 60 × 60 × 8 mm auf XY, obere Kanten 1 mm gefast, 4 Bohrungen Ø 6,6 mm auf Lochkreis 45 mm, ohne weitere Bohrung; Sollvolumen etwa 27 590 mm³). Prüfe ihn mit `check_design`.
2. Gegenprüfung im Terminal am offenen Fenster (Exit-Code `0`, alle Regeln `ok`; optional `--short` für eine Zeile je Regel sowie `--profile fdm_0.4` oder `cnc_alu`):

```powershell
# Windows (PowerShell)
& $HOME\mechvane-venv\Scripts\mechvane check
```

```sh
# Linux
~/mechvane-venv/bin/mechvane check
```

*(Im geklonten Repo liegt die Referenz `tests/reference/flansch.build.json`, und `python3 tests/reference/check.py flansch` prüft zudem Volumen und Bounding-Box; nutzt `SOLIDCRAFT_CLI` oder `PATH`.)*

## 7. Plugin `mechvane-checks` (optional, ohne Rust-Toolchain)
Alle Plugins stehen im SolidCraft-Workshop: [Design checks](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-checks), [Bolted connection](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-bolted), [Design knowledge](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-knowledge) und [Design knowledge + your own sources](https://workshop.solidcraft.io/plugin/nilsgollub/mechvane-knowledge-own). Die folgenden Schritte beschreiben die Installation von Hand aus dem GitHub-Release.

Das Plugin bringt die zehn Mechvane-Konstruktionsprüfungen inklusive klickbarem Befund-Panel direkt in den Ribbon-Reiter **Inspect** von SolidCraft (Gruppen **Holes**, **Walls**, **Make** sowie `all-rules`; benötigt SolidCraft ≥ **0.69.0**). Die fertige Paketdatei hängt (bei 0.1.3 ohne `.sha256`, von Hand angehängt; ab der nächsten Version automatisch) an jedem [GitHub-Release](https://github.com/mechvane/mechvane/releases) (`mechvane-checks-<version>.zip` mit `.sha256`-Datei) – eine Rust-Toolchain ist dafür nicht nötig.

1. **`mechvane-checks-<version>.zip` herunterladen** (passend zur installierten Mechvane-Version) und die SHA256-Prüfsumme gegen die Release-Notes bzw. `mechvane-checks-<version>.zip.sha256` prüfen.
2. **Vorab prüfen (`dry_run`):** `plugin.install` prüft das Archiv, gibt `approval`- und `archive`-Hash aus und installiert noch nichts (niemals aus einer MCP-Sitzung aufrufen, sondern über `solidcraft-cli` oder in der SolidCraft-App unter **Preferences › Plugins**; `solidcraft-cli` liegt im SolidCraft-Ordner bzw. im Cache von `mechvane setup`):

```sh
# Linux (im Ordner mit der heruntergeladenen ZIP-Datei; JSON löst ~ nicht auf)
solidcraft-cli exec plugin.install "{\"path\":\"$(pwd)/mechvane-checks-<version>.zip\",\"dry_run\":true}"
```

```powershell
# Windows (PowerShell, im Ordner mit der heruntergeladenen ZIP-Datei)
$zip = (Resolve-Path .\mechvane-checks-<version>.zip).Path.Replace('\', '\\')
solidcraft-cli exec plugin.install "{`"path`":`"$zip`",`"dry_run`":true}"
```

   Vergleiche `archive` aus der Ausgabe mit der SHA256-Prüfsumme des Releases. (PowerShell 5.1 braucht vor inneren Anführungszeichen `\"` statt `` `" ``.)
3. **Installieren:** Denselben Befehl mit `approval` und `archive` aus Schritt 2 erneut ausführen (bei einem Update eines bereits installierten Plugins zusätzlich `"replace":true` setzen):

```sh
# Linux
solidcraft-cli exec plugin.install "{\"path\":\"$(pwd)/mechvane-checks-<version>.zip\",\"approval\":\"<approval>\",\"archive\":\"<archive>\"}"
```

```powershell
# Windows (PowerShell)
solidcraft-cli exec plugin.install "{`"path`":`"$zip`",`"approval`":`"<approval>`",`"archive`":`"<archive>`"}"
```

   Danach listet `solidcraft-cli exec plugin.list` die `mechvane-checks`-Einträge auf, und SolidCraft zeigt sie im Reiter **Inspect**.

**Nach einem Update** gilt die alte Freigabe nicht mehr (der Hash enthält die Version). Meldet SolidCraft „stored plugin grants need re-approval“, das Plugin unter **Preferences › Plugins** neu freigeben.

**So findest du die Einträge:** alle Plugins stehen auch im Reiter **Model**, Gruppe **Plugins**; ein Klick auf den Gruppennamen öffnet das ganze Menü. Die Befehlssuche von SolidCraft listet Plugin-Einträge nicht auf. `all-rules` füllt die Tabelle **Mechvane findings** unten im Fenster; der Dialog zeigt dasselbe Ergebnis zusätzlich als JSON.

Das zweite Plugin `mechvane-bolted` (`mechvane-bolted-<version>.zip`, Verschraubung in einem Schritt, ab 0.2.0) wird genauso installiert. Es ändert das Modell und fragt deshalb eine eigene Freigabe ab; die Prüfungen ändern das Modell weiterhin nicht. SolidCraft zeigt es im Reiter **Model**.

Der Wissenskatalog kommt als eines von zwei Paketen (ab 0.4.0, SolidCraft ≥ 0.70): `mechvane-knowledge` (öffentlicher Katalog, ohne Ordner und Berechtigungen) oder `mechvane-knowledge-own` (derselbe Katalog und eigene Quellen, verlangt beim Installieren den Ordner `store`, siehe [own-sources.md](own-sources.md)). Nur eines davon installieren.

**Für den Agenten** sind die Einträge der Plugins eigene Befehle im offenen Fenster. Zuerst einmal `plugin.tools` aufrufen (vorher heißt es „unknown command“), dann mit der Freigabe aus `plugin.inspect` und den Angaben unter `params`:

```json
{"id": "mechvane-bolted.bolted-connection",
 "params": {"approval": "<approval>",
            "params": {"at": [{"type": "face", "body": "Lid", "point": [20, 20, 18]}], "size": "M6"}}}
```

Stehen die Angaben neben `approval` statt unter `params`, liest SolidCraft sie nicht: Die Verschraubung meldet dann „pick where the bolt goes“, die Prüfungen laufen mit dem Standardprofil.

## 8. Häufige Fehler
- **`SolidCraft CLI … not installed`:** Der Download ist gescheitert (Netz, Speicherplatz, Schreibrechte; der Grund steht in der Zeile). `mechvane setup` noch einmal ausführen; ein beschädigtes Archiv im Cache wird dabei neu geladen.
- **`SolidCraft's command line … not found`:** `mechvane setup` fehlt noch, oder `SOLIDCRAFT_CLI` zeigt auf eine Datei, die es nicht gibt.
- **`SolidCraft ended unexpectedly` oder `timeout: SolidCraft did not answer in time`:** Die Sitzung hinter einem Dokument ist verloren, Änderungen seit dem letzten Speichern auch. `open_document` auf dieselbe Datei lädt den gespeicherten Stand.
- **`invalid choice: 'check'` oder `connect_window` fehlt:** Mechvane ist zu alt (0.1.0a25 und älter kennen beides nicht). `pip install --upgrade mechvane` in der venv, danach `mechvane --help` zeigt `check`.
- **`no running SolidCraft window found`:** In SolidCraft **Let AI agents connect** einschalten oder App mit `--control PORT` starten.
- **`stale files from an app that was force-quit`:** Verwaiste `.token`/`.pid`-Dateien im Steuerordner → App neu starten oder alte Dateien dort löschen.
- **`several SolidCraft windows are open`:** Mehrere Fenster offen → `connect_window` mit `address="127.0.0.1:PORT"` aufrufen.
- **`another tab is in front`:** Tab gewechselt → ursprünglichen Tab wieder öffnen oder `close_document` + `connect_window`.
- **PowerShell `Unerwartetes Token` / Befehl nicht gefunden:** `&` vor `$HOME\...` setzen; ohne `PATH`-Eintrag `python -m mechvane <unterbefehl>`.
- **Windows-Grafik (`WGPU_BACKEND`):** Bei reiner Intel-Grafik setzt Mechvane für die CLI-Prozesse, die es selbst startet, `WGPU_BACKEND=dx12` als Behelf gegen Vulkan-Abstürze bei runden Flächen (ein Workaround, die Ursache liegt im Intel-Vulkan-Treiber und in SolidCraft); bei NVIDIA/AMD bleibt Vulkan aktiv. Manuell gesetztes `WGPU_BACKEND` wird nicht überschrieben. Stand 2026-12-14 (Surface mit Intel Iris Plus): `solidcraft-cli` 0.60.0 und 0.64.0 stürzen beim Speichern eines Teils mit Rundfläche ohne die Variable mit `0xC0000005` ab; das App-Fenster 0.64.0 läuft auch ohne. Wer `solidcraft-cli` ohne Mechvane aufruft, setzt die Variable im Prozess.
- **Befehl am Fenster abgelehnt:** Datei-, Speicher- und Baugruppenbefehle arbeiten nicht im ungesicherten Fenster (`save_document` lehnt ab, `add_joint`/`bolted_connection` brauchen Dateien).
