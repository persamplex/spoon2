"""Build the standalone Spoon2 Windows launcher for the web panel."""

import argparse
from base64 import encodebytes
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
FILES = ("requirements.txt", "windows/Start-Spoon2.cmd", "windows/connection_settings.py",
         "windows/spoon2_bridge.py")


def package(output):
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
        for name in FILES:
            bundle.write(ROOT / name, Path("bridge") / name)
    data = archive.getvalue()
    digest = sha256(data).hexdigest()
    extract = (
        "import base64, hashlib, io, os, pathlib, sys, zipfile; "
        "source = pathlib.Path(os.environ['SPOON2_INSTALLER']); "
        "data = base64.b64decode(source.read_bytes().split(b'\\r\\n:SPOON2_PAYLOAD\\r\\n', 1)[1]); "
        "hashlib.sha256(data).hexdigest() == os.environ['SPOON2_PACKAGE_HASH'] "
        "or sys.exit('The Spoon2 installer is damaged. Download it again.'); "
        "zipfile.ZipFile(io.BytesIO(data)).extractall(os.environ['SPOON2_PACKAGE_DIR'])"
    )
    lines = [
        "@echo off",
        "setlocal",
        'set "SPOON2_INSTALLER=%~f0"',
        f'set "SPOON2_PACKAGE_HASH={digest}"',
        f'set "SPOON2_PACKAGE_DIR=%LOCALAPPDATA%\\Spoon2\\packages\\{digest[:16]}"',
        f'py -3 -I -c "{extract}"',
        "if errorlevel 1 (",
        "    echo Could not unpack Spoon2. Install Python and the py launcher, or download the file again.",
        "    exit /b 1",
        ")",
        'call "%SPOON2_PACKAGE_DIR%\\bridge\\windows\\Start-Spoon2.cmd" %*',
        "exit /b %errorlevel%",
        ":SPOON2_PAYLOAD",
        *encodebytes(data).decode("ascii").splitlines(),
        "",
    ]
    content = "\r\n".join(lines).encode("ascii")
    output.write_bytes(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    package(parser.parse_args().output)
