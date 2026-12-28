"""Lets `python3 app.py` work on a fresh copy: installs the packages into .venv once, then starts again from there."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
PYTHON = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
NEEDED = ("anthropic", "dotenv", "fastapi", "multipart", "PIL", "pillow_heif", "pypdf", "uvicorn")


def ready(python: Path) -> bool:
    return python.exists() and subprocess.run([str(python), "-c", "import " + ", ".join(NEEDED)], capture_output=True).returncode == 0


def ensure_packages() -> None:
    if all(importlib.util.find_spec(name) for name in NEEDED):
        return
    if sys.version_info < (3, 11):
        raise SystemExit(f"Sage needs Python 3.11 or later. This is {sys.version.split()[0]}. Get it from https://www.python.org/downloads/")
    if not ready(PYTHON):
        print("First run: installing packages into .venv. This can take a minute.", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(HERE / ".venv")], check=True)
        subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(HERE / "requirements.txt")], check=True)
        if not ready(PYTHON):
            raise SystemExit("The packages did not install. Try: .venv/bin/pip install -r requirements.txt")
    try:
        raise SystemExit(subprocess.run([str(PYTHON), *sys.argv]).returncode)
    except KeyboardInterrupt:       # Ctrl + C stops the app
        raise SystemExit(0)
