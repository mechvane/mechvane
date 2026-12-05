"""The `mechvane` command: setup, mcp and check.

  mechvane setup                 download the pinned SolidCraft CLI into the cache
  mechvane mcp                   run the MCP server on stdio (for Claude Code and other agents)
  mechvane check [file]          run design rule checks on a .solidcraft file or open SolidCraft window
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import install


def cmd_setup(args) -> int:
    cli = install.install_cli()
    print(f"SolidCraft CLI {install.VERSION}: {cli}")
    out = subprocess.run([str(cli), "--version"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=60)
    if out.returncode != 0:
        print(f"  but it does not start: {(out.stderr or out.stdout).strip()}", file=sys.stderr)
        return 1
    print(f"  {out.stdout.strip()}")
    print("Ready. Next: connect your agent (mechvane mcp) and the SolidCraft app you have open, see docs/installation.md")
    return 0


def cmd_mcp(args) -> int:
    if args.workspace:
        os.environ["MECHVANE_WORKSPACE"] = args.workspace
    from .server import main

    main()
    return 0


_SEVERITY_ORDER = {"fail": 0, "warn": 1, "ok": 2}


def _finding_severity(finding: dict) -> int:
    return _SEVERITY_ORDER.get(str(finding.get("status", "ok")).lower(), 2)


def _pick_short_finding(findings: list[dict]) -> dict | None:
    """Select the most severe or tightest finding to represent a rule in --short output."""
    if not findings:
        return None
    best_sev = min(_finding_severity(f) for f in findings)
    candidates = [f for f in findings if _finding_severity(f) == best_sev]
    numeric = [f for f in candidates if f.get("value") is not None and f.get("threshold") is not None]
    if numeric:
        pick = max if best_sev < 2 else min
        return pick(numeric, key=lambda f: abs(f["value"] - f["threshold"]))
    with_val = [f for f in candidates if f.get("value") is not None]
    return with_val[0] if with_val else candidates[0]


def _format_check_short(result: dict) -> str:
    """Format a design_rules.check() result as one line per rule followed by the verdict."""
    rules = result.get("rules")
    if isinstance(rules, dict):
        items = [
            (name, str(data.get("status", "ok")).lower(), data.get("findings", []), int(data.get("ok_count", 0) or 0))
            for name, data in rules.items()
        ]
    else:
        grouped: dict[str, list[dict]] = {}
        for f in result.get("checks", []):
            grouped.setdefault(f.get("rule", ""), []).append(f)
        items = []
        for name, fs in grouped.items():
            best = min(fs, key=_finding_severity)
            items.append((name, str(best.get("status", "ok")).lower(), fs, 0))

    lines = []
    for name, status, findings, ok_count in items:
        if not findings and status == "ok":
            if ok_count > 0:
                lines.append(f"[OK] {name} ({ok_count} passed)")
            continue
        finding = _pick_short_finding(findings)
        tag = status.upper()
        if finding is None:
            lines.append(f"[{tag}] {name}")
            continue
        val = finding.get("value")
        thr = finding.get("threshold")
        if val is not None and thr is not None:
            line = f"[{tag}] {name}: value={val} threshold={thr}"
        elif val is not None:
            line = f"[{tag}] {name}: value={val}"
        else:
            msg = " ".join(str(finding.get("message", "")).split())
            line = f"[{tag}] {name}: {msg}" if msg else f"[{tag}] {name}"
        if len(findings) > 1:
            line += f" ({len(findings)} findings)"
        loc = finding.get("location")
        face = loc.get("face") if isinstance(loc, dict) else None
        if face:
            line += f" at {face}"
        lines.append(line)
    if result.get("material"):
        lines.append(f"material: {result['material']}")
    lines.append(result["summary"])
    return "\n".join(lines)


def _format_source_lines(src: dict) -> list[str]:
    """Format a rule or finding source dictionary into indented text lines."""
    lines = []
    title = src.get("titel") or src.get("entry") or ""
    ref_parts = [p for p in (src.get("entry"), src.get("stelle"), src.get("url")) if p]
    if title and ref_parts:
        lines.append(f"  source: {title} ({', '.join(ref_parts)})")
    elif ref_parts:
        lines.append(f"  source: {', '.join(ref_parts)}")
    elif title:
        lines.append(f"  source: {title}")
    zitat = src.get("zitat")
    if zitat:
        lines.append(f'  quote: "{zitat}"')
    return lines


def _format_finding_lines(rule: str, finding: dict, include_source: bool = True) -> list[str]:
    """Format a single check_design finding for terminal output."""
    status = str(finding.get("status", "ok")).upper()
    msg = finding.get("message", "")
    lines = [f"[{status}] {rule}: {msg}"]
    details = []
    if finding.get("value") is not None:
        details.append(f"value: {finding['value']}")
    if finding.get("threshold") is not None:
        details.append(f"threshold: {finding['threshold']}")
    loc = finding.get("location") or {}
    for key in ("face", "edge", "body"):
        if loc.get(key):
            details.append(f"{key}: {loc[key]}")
            break
    if details:
        lines.append("  " + " | ".join(details))
    if include_source and isinstance(finding.get("source"), dict):
        lines.extend(_format_source_lines(finding["source"]))
    return lines


def _format_check_text(result: dict, short: bool = False) -> str:
    """Format a design_rules.check() result for readable terminal output."""
    if short:
        return _format_check_short(result)
    lines = [result["summary"]]
    if result.get("material"):
        mat_src = result.get("material_source")
        mat_line = f"Material: {result['material']}" + (f" ({mat_src})" if mat_src else "")
        lines.append(mat_line)
    rules = result.get("rules")
    if isinstance(rules, dict):
        for rule, data in rules.items():
            findings = data.get("findings", [])
            ok_count = int(data.get("ok_count", 0) or 0)
            rule_src = data.get("source")
            for finding in findings:
                lines.extend(_format_finding_lines(rule, finding, include_source=not isinstance(rule_src, dict)))
            if ok_count > 0 and not any(f.get("status") == "ok" for f in findings):
                lines.append(f"[OK] {rule}: {ok_count} passed")
            if isinstance(rule_src, dict) and (findings or ok_count > 0):
                lines.extend(_format_source_lines(rule_src))
    else:
        for finding in result.get("checks", []):
            lines.extend(_format_finding_lines(finding.get("rule", ""), finding, include_source=True))
    return "\n".join(lines)


def cmd_check(args) -> int:
    from . import design_rules, hole_tables
    from .documents import PART, Workspace
    from .solidcraft import SolidCraftError

    if args.material:
        try:
            hole_tables.normalize_material(args.material)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2

    vec = design_rules.parse_build_direction("+Z", allow_vector=False)
    ws = None
    tmp_dir = None
    try:
        if args.file:
            path = Path(args.file)
            if not path.is_file():
                print(f"not found: {path}", file=sys.stderr)
                return 2
            resolved = path.resolve()
            ws = Workspace(resolved.parent)
            doc = ws.open(resolved.name)
        else:
            tmp_dir = tempfile.TemporaryDirectory(prefix="mechvane-check-")
            ws = Workspace(tmp_dir.name)
            doc = ws.connect_window()
        doc = ws.get(doc.name, PART)
        verbose = bool(args.verbose or (args.short and not args.json))
        result = design_rules.check(doc, profile=args.profile, build_direction=vec, material=args.material, verbose=verbose)
    except (SolidCraftError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        if ws is not None:
            try:
                ws.close_all()
            except Exception:
                pass
        if tmp_dir is not None:
            tmp_dir.cleanup()

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(_format_check_text(result, short=args.short))

    has_fail = (
        result.get("verdict") == "fail"
        or any(r.get("status") == "fail" for r in (result.get("rules") or {}).values())
        or any(c.get("status") == "fail" for c in result.get("checks", []))
    )
    return 1 if has_fail else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mechvane", description="Mechvane: parametric CAD, you and your agent on the same model, on SolidCraft")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="download the pinned SolidCraft CLI")
    p.set_defaults(func=cmd_setup)
    p = sub.add_parser("mcp", help="run the MCP server on stdio")
    p.add_argument("--workspace", help="folder for new documents (default: $MECHVANE_WORKSPACE)")
    p.set_defaults(func=cmd_mcp)
    p = sub.add_parser("check", help="check a part against design rules")
    p.add_argument("file", nargs="?", help="a .solidcraft part file (default: active design in open SolidCraft window)")
    p.add_argument("--profile", choices=["fdm_0.4", "cnc_alu"], help="manufacturing profile (default: saved in file, else fdm_0.4)")
    p.add_argument("--material", metavar="NAME", help="material for thread depth rules (e.g. steel, alu, brass)")
    p.add_argument("--json", action="store_true", help="output check_design JSON unchanged")
    p.add_argument("--short", action="store_true", help="one line per rule (status, value, threshold) followed by verdict")
    p.add_argument("--verbose", action="store_true", help="include detailed 'ok' findings")
    p.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
