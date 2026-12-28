"""Build a portable source bundle for Windows or macOS.

The application is intentionally distributed as a Python source bundle.  The
bundle has no machine-specific paths and keeps user data outside the archive.
Both operating systems use the same ZIP format and differ only in the helper
script included for starting the application.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "dist"
ARCHIVE_VERSION = 1
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
STARTERS = {
    "windows": "platform/start_windows.cmd",
    "macos": "platform/start_macos.command",
}
OPENWEBUI_STARTERS = {
    "windows": "platform/start_openwebui_windows.cmd",
    "macos": "platform/start_openwebui.command",
}
MACOS_APP_ROOT = "platform/LawWorkbench.app"
INCLUDED_ROOTS = ("backend", "frontend", "platform", "README.md")
EXCLUDED_PARTS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", "data", "work", "dist",
}
EXCLUDED_NAMES = {".env", ".env.local", ".env.production", ".env.development"}
EXCLUDED_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".pem", ".key"}


def _is_safe_source_path(relative: Path) -> bool:
    if not relative.parts or any(part in EXCLUDED_PARTS for part in relative.parts):
        return False
    if relative.name in EXCLUDED_NAMES or relative.name.startswith(".env."):
        return False
    if relative.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    if relative.name.endswith(".pyc"):
        return False
    return True


def collect_files(target: str) -> list[Path]:
    """Return source files included in a target bundle."""
    if target not in STARTERS:
        raise ValueError(f"unsupported target platform: {target}")
    result: set[Path] = set()
    for root_name in INCLUDED_ROOTS:
        root = ROOT / root_name
        if root.is_file():
            candidates = [root]
        elif root.is_dir():
            candidates = [item for item in root.rglob("*") if item.is_file()]
        else:
            raise FileNotFoundError(f"required bundle path is missing: {root_name}")
        for item in candidates:
            relative = item.relative_to(ROOT)
            if _is_safe_source_path(relative):
                if MACOS_APP_ROOT in relative.as_posix() and target != "macos":
                    continue
                if relative.as_posix() == "platform/start_openwebui_windows.vbs" and target != "windows":
                    continue
                if relative.parent == Path("platform") and relative.name in {
                    "start_windows.cmd", "start_macos.command",
                    "start_openwebui_windows.cmd",
                    "start_openwebui.command",
                } and relative.as_posix() not in {STARTERS[target], OPENWEBUI_STARTERS[target]}:
                    continue
                result.add(relative)

    for starter in (STARTERS[target], OPENWEBUI_STARTERS[target]):
        startup = Path(starter)
        if startup not in result:
            raise FileNotFoundError(f"required startup script is missing: {startup}")
    return sorted(result, key=lambda path: path.as_posix())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest(target: str, files: list[Path]) -> dict:
    return {
        "format": "law-workbench-source-bundle",
        "format_version": ARCHIVE_VERSION,
        "target": target,
        "runtime": "Python 3.12 or newer",
        "files": [
            {"path": path.as_posix(), "sha256": _sha256(ROOT / path), "size": (ROOT / path).stat().st_size}
            for path in files
        ],
    }


def _zip_info(name: str, source: Path | None = None) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    executable = source is not None and (
        source.suffix == ".command" or "/Contents/MacOS/" in name
    )
    if executable:
        info.external_attr = (0o100755 & 0xFFFF) << 16
    else:
        info.external_attr = (0o100644 & 0xFFFF) << 16
    return info


def build_bundle(target: str, output_dir: str | Path = DEFAULT_OUTPUT_DIR) -> Path:
    """Build one bundle and return its archive path."""
    files = collect_files(target)
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    archive_path = output / f"law-workbench-{target}.zip"
    manifest = _manifest(target, files)
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            source = ROOT / relative
            archive.writestr(_zip_info(relative.as_posix(), source), source.read_bytes())
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        archive.writestr(_zip_info("package-manifest.json"), manifest_bytes)
    return archive_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=(*STARTERS, "all"), default="all")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    targets = tuple(STARTERS) if args.platform == "all" else (args.platform,)
    for target in targets:
        archive = build_bundle(target, args.output_dir)
        print(archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
