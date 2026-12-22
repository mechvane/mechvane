"""Package check for the checks plugin (#361): plugin check, plugin.inspect and plugin.install dry run must agree.

Usage: package_check.py [zip] [dir]   (env SOLIDCRAFT_CLI names the solidcraft-cli binary)
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def run_json(cli, *args):
    r = subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8")
    if r.stderr.strip():
        print(r.stderr.strip(), file=sys.stderr)
    if r.returncode != 0:
        print(r.stdout, file=sys.stderr)
        sys.exit(r.returncode or 1)
    return json.loads(r.stdout)


def main(argv):
    cli = os.environ["SOLIDCRAFT_CLI"]
    pkg_zip = argv[1] if len(argv) > 1 else "plugins/checks/mechvane-checks.zip"
    pkg_dir = argv[2] if len(argv) > 2 else "plugins/checks/mechvane-checks"

    chk = run_json(cli, "plugin", "check", "--json", pkg_zip)
    problems = chk.get("problems", [])
    if not chk.get("ok") or problems:
        for p in problems:
            print(f"plugin check [{p.get('severity', 'error')}] {p.get('field', '')}: {p.get('problem', '')}", file=sys.stderr)
        sys.exit("plugin check reported problems")

    insp = run_json(cli, "exec", "plugin.inspect", json.dumps({"path": str(Path(pkg_dir).resolve())}))
    dry = run_json(cli, "exec", "plugin.install", json.dumps({"path": str(Path(pkg_zip).resolve()), "dry_run": True}))
    zip_sha = hashlib.sha256(Path(pkg_zip).read_bytes()).hexdigest()

    approval = chk.get("approval")
    if not approval:
        sys.exit("plugin check --json returned no approval hash")
    if insp.get("approval") != approval or dry.get("approval") != approval:
        sys.exit("approval hash mismatch between plugin.check, plugin.inspect and plugin.install dry_run")
    if dry.get("archive") != zip_sha:
        sys.exit(f"archive sha256 mismatch: dry_run={dry.get('archive')} vs file={zip_sha}")

    manifest = insp.get("manifest") or {}
    # the plugin carries the version of the release (pyproject.toml): bump both together, else the installed plugin names an old one
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if pyproject.is_file():
        import tomllib
        want = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
        if manifest.get("version") != want:
            sys.exit(f"plugin.json version {manifest.get('version')} differs from pyproject.toml {want}: bump both for a release")
    print(f"plugin.check/inspect ok: id={manifest.get('id')} version={manifest.get('version')} approval={approval} archive={zip_sha}")


if __name__ == "__main__":
    main(sys.argv)
