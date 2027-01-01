"""Set up the local development environment, validate the demo and run tests."""
import os
from pathlib import Path
import subprocess
import sys
import venv


def main():
    if sys.version_info < (3, 12):
        raise SystemExit("CatalogIQ requires Python 3.12 or newer.")
    root = Path(__file__).resolve().parent
    folder = root / ".venv"
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if folder.is_symlink() or (folder.exists() and not (folder / "pyvenv.cfg").is_file()):
        raise SystemExit("The .venv path is already in use. Extract to a fresh folder.")

    print("1/5  Preparing the project environment", flush=True)
    if not python.is_file():
        venv.EnvBuilder(with_pip=True).create(folder)
    steps = [
        ("Installing project and test dependencies",
         ["pip", "install", "--disable-pip-version-check", "-e", ".[dev]"]),
        ("Checking installed dependencies", ["pip", "check"]),
        ("Validating the sample", ["catalogiq", "examples/sample.json"]),
        ("Running the tests", ["pytest", "-q"]),
    ]
    for step, (title, args) in enumerate(steps, 2):
        print(f"{step}/5  {title}", flush=True)
        result = subprocess.run([str(python), "-m", *args], cwd=root)
        if result.returncode:
            raise SystemExit(f"Stopped at step {step}. Check the message above.")
    print("CatalogIQ setup and tests completed.")


if __name__ == "__main__":
    main()
