"""Build the versioned extension ZIP and its update metadata."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile


def package(source, output):
    version = json.loads((source / "manifest.json").read_text())["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise SystemExit("Expected a three-part Spoon2 version.")
    files = sorted(source.iterdir())
    if any(not entry.is_file() or entry.is_symlink() or
           not re.fullmatch(r"[a-zA-Z0-9_-]+\.(js|json|css|html|png)", entry.name) for entry in files):
        raise SystemExit("Update packages require the flat Spoon2 extension layout.")
    output.mkdir(parents=True, exist_ok=True)
    name = f"Spoon2-{version}.zip"
    with ZipFile(output / name, "w", ZIP_DEFLATED) as archive:
        for entry in files:
            archive.write(entry, entry.name)
    digest = hashlib.sha256((output / name).read_bytes()).hexdigest()
    (output / "latest.json").write_text(json.dumps({
        "version": version, "file": name, "sha256": digest,
    }, indent=2) + "\n")
    print(output / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(args.source, args.output)
