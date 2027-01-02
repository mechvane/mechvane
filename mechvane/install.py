"""Download and locate the pinned SolidCraft CLI release, for `mechvane setup`.

The release archive for this platform is downloaded once into the Mechvane cache directory and
checked against a pinned SHA256. Lookup order for the CLI: $SOLIDCRAFT_CLI, the cached download,
then `solidcraft-cli` on PATH.
"""

import hashlib
import os
import platform
import shutil
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.80.0"
BASE_URL = f"https://github.com/tangency-labs/solidcraft/releases/download/v{VERSION}/"

if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
    CACHE = Path(os.environ["LOCALAPPDATA"]) / "mechvane"
else:
    CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mechvane"

# Release assets per (system, machine), SHA256 from the GitHub release.
ASSETS = {
    ("linux", "x86_64"): (f"solidcraft-cli-{VERSION}-linux-x86_64.tar.gz",
                            "c5dd4e3825644b31a2f049091d56d8842fd01255594a5b843099b52f8d8513f1"),
    ("linux", "aarch64"): (f"solidcraft-cli-{VERSION}-linux-aarch64.tar.gz",
                            "2b9b63741915ced3b1e3131c7f2d78836d0e7b2f085e1dfb1b04ffbeb35154c3"),
    ("windows", "x86_64"): (f"solidcraft-cli-{VERSION}-windows-x64.zip",
                            "a2ee12bcd8ea5a55714df260707cf84e6860c677b9aa785e047b291ef8d7f183"),
    ("windows", "aarch64"): (f"solidcraft-cli-{VERSION}-windows-arm64.zip",
                            "9d60f25ff2ba09a2055a7e9874181f968c87cf1c7d603dad189219670bd30f63"),
    # No universal CLI zip since SolidCraft 0.60: one archive per architecture.
    ("darwin", "aarch64"): (f"solidcraft-cli-{VERSION}-macos-aarch64.zip",
                            "ffb828b5f15421ca83cb72ceeb1d7978a90ea81d36fa23c9d8e63eaff09cead4"),
    ("darwin", "x86_64"): (f"solidcraft-cli-{VERSION}-macos-x86_64.zip",
                            "5b988e01e27b26b21a45b756d1f8de191e3507908d5145a8a15fbb65aefb61d0"),
}

MACHINES = {"amd64": "x86_64", "x64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}


class NoRelease(RuntimeError):
    """SolidCraft has no CLI release for this platform: trying again does not help."""


def platform_key() -> tuple[str, str]:
    system = platform.system().lower()
    return (system, MACHINES.get(platform.machine().lower(), platform.machine().lower()))


def exe_name() -> str:
    return "solidcraft-cli.exe" if sys.platform == "win32" else "solidcraft-cli"


def install_dir() -> Path:
    system, machine = platform_key()
    return CACHE / f"solidcraft-cli-{VERSION}-{system}-{machine}"


def cached_cli() -> Path | None:
    """The CLI from a previous `mechvane setup`, or None."""
    root = install_dir()
    if not root.is_dir():
        return None
    return next((p for p in sorted(root.rglob(exe_name())) if p.is_file()), None)


def find_cli() -> str:
    """Executable to start for `solidcraft-cli mcp`."""
    env = os.environ.get("SOLIDCRAFT_CLI")
    if env:
        return env
    cached = cached_cli()
    if cached:
        return str(cached)
    return shutil.which("solidcraft-cli") or "solidcraft-cli"


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _download(url: str, target: Path, sha256: str, log=print) -> None:
    """Stream url into target, checking the SHA256 before the file is kept."""
    tmp = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if total and done % (16 << 20) < (1 << 20):
                    log(f"  {done >> 20} / {total >> 20} MB")
        if done < total:
            raise RuntimeError(f"{target.name}: the download broke off after {done} of {total} bytes")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if digest.hexdigest() != sha256:
        tmp.unlink()
        raise RuntimeError(f"{target.name}: SHA256 {digest.hexdigest()} does not match the pinned {sha256}")
    tmp.replace(target)


def _safe_members(names, asset: str) -> None:
    for name in names:
        if name.startswith(("/", "\\")) or ".." in Path(name.replace("\\", "/")).parts:
            raise RuntimeError(f"{asset}: unsafe path {name}")


def _extract(archive: Path, target: Path, asset: str) -> None:
    if asset.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            _safe_members(z.namelist(), asset)
            z.extractall(target)
        return
    with tarfile.open(archive) as t:
        members = t.getmembers()
        _safe_members([m.name for m in members], asset)
        for m in members:
            if (m.issym() or m.islnk()) and (m.linkname.startswith("/") or ".." in Path(m.linkname).parts):
                raise RuntimeError(f"{asset}: unsafe link {m.name} -> {m.linkname}")
        extra = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        t.extractall(target, members=members, **extra)


def install_cli(log=print) -> Path:
    """Download and unpack the pinned CLI for this platform unless it is already cached."""
    cached = cached_cli()
    if cached:
        return cached
    key = platform_key()
    if key not in ASSETS:
        raise NoRelease(f"no SolidCraft {VERSION} CLI release for {key[0]} {key[1]}; "
                        "install solidcraft-cli yourself and put it on PATH or set SOLIDCRAFT_CLI")
    asset, sha256 = ASSETS[key]
    CACHE.mkdir(parents=True, exist_ok=True)
    archive = CACHE / asset
    if archive.is_file() and _sha256(archive) != sha256:  # cut off or changed since it was put there
        log(f"{asset} in the cache is damaged, downloading it again")
        archive.unlink()
    if not archive.is_file():
        log(f"Downloading {asset} ...")
        _download(BASE_URL + asset, archive, sha256, log=log)
    target = install_dir()
    tmp = target.with_name(target.name + ".unpack")
    shutil.rmtree(tmp, ignore_errors=True)
    _extract(archive, tmp, asset)
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    archive.unlink()
    cli = cached_cli()
    if cli is None:
        raise RuntimeError(f"{asset}: no {exe_name()} in the archive")
    if sys.platform != "win32":
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return cli
