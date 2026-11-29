"""Package source without virtual environments, hardware settings or caches."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "flow8_control"))
from backend import __version__
DIST = ROOT / "dist"
DIST.mkdir(exist_ok=True)
excluded = {".venv", "__pycache__", ".pytest_cache", ".data", ".git", "dist", "artifacts"}
public_roots = {".github", "flow8_control", "tests", "tools", "docs"}
public_files = {"README.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY.md", "repository.yaml", "requirements.txt", ".gitignore", "preview.html"}
private_files = {"HANDOFF.md", "hardware-readout.json", "options.json", "last_dump.bin"}
archive = DIST / f"flow8-control-{__version__}.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT)
        if not path.is_file() or any(part in excluded for part in relative.parts):
            continue
        if relative.parts[0] not in public_roots and str(relative) not in public_files:
            continue
        if path.name in private_files or path.suffix in {".pyc", ".bin"}:
            continue
        bundle.write(path, Path("flow8-control") / relative)
preview = DIST / "flow8-control-preview.html"
shutil.copyfile(ROOT / "preview.html", preview)
print(json.dumps({"artifacts": [
    {"path": str(path), "bytes": path.stat().st_size,
     "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    for path in (preview, archive)
]}, ensure_ascii=True))
