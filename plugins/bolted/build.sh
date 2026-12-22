#!/bin/bash
# Build the bolted connection plugin (#222): wasm32 core module -> component -> package folder and zip.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
PY=$(command -v python3 || command -v python)
cargo build --release --target wasm32-unknown-unknown
wasm-tools component new target/wasm32-unknown-unknown/release/mechvane_bolted.wasm \
  -o mechvane-bolted/mechvane-bolted.wasm
(cd mechvane-bolted && rm -f ../mechvane-bolted.zip && "$PY" -c "
import glob, zipfile
with zipfile.ZipFile('../mechvane-bolted.zip', 'w') as z:
    z.write('plugin.json')
    z.write('mechvane-bolted.wasm')
    for icon in sorted(glob.glob('icons/*.svg')):
        z.write(icon)")
ls -l mechvane-bolted/mechvane-bolted.wasm mechvane-bolted.zip
