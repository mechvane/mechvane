#!/bin/bash
# Build the knowledge plugin (#591): wasm32 core module -> component -> package folder and zip. Two packages from one code:
# mechvane-knowledge (the public catalog) and mechvane-knowledge-own (the user's own sources too, #594).
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
PY=$(command -v python3 || command -v python)
build() {  # package, cargo arguments
  local id=$1
  shift
  cargo rustc --lib --crate-type cdylib --release --target wasm32-unknown-unknown "$@"
  wasm-tools component new target/wasm32-unknown-unknown/release/mechvane_knowledge.wasm -o "$id/$id.wasm"
  "$PY" -c "
import glob, zipfile
with zipfile.ZipFile('$id.zip', 'w', compression=zipfile.ZIP_DEFLATED) as z:
    z.write('$id/plugin.json', 'plugin.json')
    z.write('$id/$id.wasm', '$id.wasm')
    for icon in sorted(glob.glob('$id/icons/*.svg')):
        z.write(icon, icon.replace('\\\\', '/').split('/', 1)[1])"
  ls -l "$id/$id.wasm" "$id.zip"
}
build mechvane-knowledge "$@"
build mechvane-knowledge-own --features own-sources "$@"
