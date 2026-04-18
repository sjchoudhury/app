"""
build_dist.py — FinRecon distribution builder.

Creates a clean, distributable ZIP (no .git, no __pycache__, no sample DB).
Run from the project root:  python backend/build_dist.py

Output:  dist/FinRecon-<version>.zip
"""
import os
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent
DIST_DIR     = PROJECT_ROOT / "dist"
VERSION_FILE = PROJECT_ROOT / "CHANGELOG.md"

EXCLUDE_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache",
    "build", "dist", ".venv", "venv", "env", ".env",
    "node_modules", ".idea", ".vscode",
}
EXCLUDE_EXTENSIONS = {".pyc", ".pyo", ".pyd", ".db"}
EXCLUDE_NAMES = {"recon_data.db", "email_config.json", ".DS_Store", "Thumbs.db"}


def _get_version() -> str:
    if VERSION_FILE.exists():
        for line in VERSION_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.search(r"##\s+v?(\d+\.\d+[\.\d]*)", line)
            if m:
                return m.group(1)
    return datetime.now().strftime("%Y%m%d")


def _should_exclude(path: Path) -> bool:
    for part in path.parts:
        if part in EXCLUDE_DIRS or part.startswith(".git"):
            return True
    if path.suffix.lower() in EXCLUDE_EXTENSIONS:
        return True
    if path.name in EXCLUDE_NAMES:
        return True
    return False


def clean_artifacts():
    print("Cleaning source tree ...")
    removed = 0
    for root, dirs, files in os.walk(PROJECT_ROOT, topdown=True):
        root_path = Path(root)
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".git")]
        for fname in files:
            fpath = root_path / fname
            if fpath.suffix in EXCLUDE_EXTENSIONS or fpath.name in EXCLUDE_NAMES:
                try:
                    fpath.unlink()
                    removed += 1
                except OSError:
                    pass
    print(f"  Removed {removed} artifact file(s).")


def build_zip() -> Path:
    version = _get_version()
    zip_name = f"FinRecon-{version}.zip"
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = DIST_DIR / zip_name

    if zip_path.exists():
        zip_path.unlink()

    print(f"Building {zip_name} ...")
    file_count = 0

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(PROJECT_ROOT.rglob("*")):
            if not fpath.is_file():
                continue
            rel = fpath.relative_to(PROJECT_ROOT)
            if _should_exclude(rel):
                continue
            arcname = Path("FinRecon") / rel
            zf.write(fpath, arcname)
            file_count += 1

        # Placeholder so users know DB is auto-created
        zf.writestr(
            "FinRecon/backend/.db_placeholder",
            "recon_data.db is created automatically on first run. Never ship a real DB here.\n",
        )

    size_kb = zip_path.stat().st_size // 1024
    print(f"Done: {zip_path.name}  ({file_count} files, {size_kb} KB)")
    return zip_path


def build_exe():
    print("Building Windows .exe with PyInstaller ...")
    backend = PROJECT_ROOT / "backend"
    cmd = [
        "pyinstaller",
        "--onefile",
        "--name", "FinRecon",
        "--add-data", f"{PROJECT_ROOT / 'frontend'}{os.pathsep}frontend",
        str(backend / "server_standalone.py"),
    ]
    try:
        subprocess.run(cmd, check=True, cwd=str(backend))
        print("  .exe built — check dist/FinRecon.exe")
    except FileNotFoundError:
        print("  PyInstaller not found — skipping. Run: pip install pyinstaller")
    except subprocess.CalledProcessError as exc:
        print(f"  PyInstaller failed ({exc}) — skipping .exe build.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="FinRecon distribution builder")
    parser.add_argument("--exe",   action="store_true", help="Also build Windows .exe via PyInstaller")
    parser.add_argument("--clean", action="store_true", help="Only clean artifacts, no ZIP")
    args = parser.parse_args()

    clean_artifacts()
    if not args.clean:
        zip_path = build_zip()
        print(f"\nDistribution ready: {zip_path}")
    if args.exe:
        build_exe()
