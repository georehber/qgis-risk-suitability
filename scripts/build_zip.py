import configparser
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = "georehber_risk_suitability"
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache", "tests"}
SKIP_EXT = {".pyc", ".pyo", ".zip"}
MAX_BYTES = 25 * 1024 * 1024


def main():
    src = os.path.join(ROOT, PLUGIN)
    meta = configparser.ConfigParser()
    meta.read(os.path.join(src, "metadata.txt"), encoding="utf-8")
    version = meta["general"]["version"]
    out_dir = os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{PLUGIN}-{version}.zip")
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, dirs, files in os.walk(src):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
            for name in sorted(files):
                if name.startswith(".") or os.path.splitext(name)[1] in SKIP_EXT:
                    continue
                full = os.path.join(folder, name)
                arc = os.path.join(PLUGIN, os.path.relpath(full, src)).replace(os.sep, "/")
                z.write(full, arc)
                count += 1
    size = os.path.getsize(out)
    if size > MAX_BYTES:
        sys.exit(f"ZIP too large: {size} bytes")
    print(f"{out}  ({count} files, {size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
