"""Build the versioned extension ZIP and its update metadata."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile


def package(source, output):
    manifest = json.loads((source / "manifest.json").read_text())
    version = manifest["version"]
    if not manifest.get("key"):
        raise SystemExit("Expected a stable public manifest key for fresh installs.")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise SystemExit("Expected a three-part Spoon2 version.")
    files = sorted(source.iterdir())
    if any(not entry.is_file() or entry.is_symlink() or
           not re.fullmatch(r"[a-zA-Z0-9_-]+\.(js|json|css|html|png)", entry.name) for entry in files):
        raise SystemExit("Update packages require the flat Spoon2 extension layout.")
    output.mkdir(parents=True, exist_ok=True)
    name = f"Spoon2-{version}.zip"
    install_name = f"Spoon2-{version}-install.zip"
    with ZipFile(output / install_name, "w", ZIP_DEFLATED) as archive:
        for entry in files:
            archive.write(entry, entry.name)

    # Old updater scripts expect the update manifest to remain keyless.
    del manifest["key"]
    with ZipFile(output / name, "w", ZIP_DEFLATED) as archive:
        for entry in files:
            if entry.name != "manifest.json":
                archive.write(entry, entry.name)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
    digest = hashlib.sha256((output / name).read_bytes()).hexdigest()
    (output / "latest.json").write_text(json.dumps({
        "version": version, "file": name, "sha256": digest,
    }, indent=2) + "\n")
    print(output / name)
    print(output / install_name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(args.source, args.output)
