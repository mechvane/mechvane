#!/bin/bash
# Build the checks plugin (#220, #221): wasm32 core module -> component -> package folder and zip.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
PY=$(command -v python3 || command -v python)
cargo build --release --target wasm32-unknown-unknown
wasm-tools component new target/wasm32-unknown-unknown/release/mechvane_checks.wasm \
  -o mechvane-checks/mechvane-checks.wasm
(cd mechvane-checks && rm -f ../mechvane-checks.zip && "$PY" -c "
import zipfile
with zipfile.ZipFile('../mechvane-checks.zip', 'w') as z:
    z.write('plugin.json')
    z.write('mechvane-checks.wasm')")
ls -l mechvane-checks/mechvane-checks.wasm mechvane-checks.zip
