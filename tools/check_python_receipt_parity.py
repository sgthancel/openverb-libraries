"""Install the published JavaScript runtime and compare shared receipt fixtures."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "packages" / "python-core" / "tests"


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        npm = "npm.cmd" if os.name == "nt" else "npm"
        subprocess.run([npm, "install", "--ignore-scripts", "--no-audit", "--no-fund",
                        "@openverb/runtime@2.0.0-beta.3"], cwd=root, check=True)
        script = root / "receipt-parity.mjs"
        shutil.copyfile(TESTS / script.name, script)
        subprocess.run([sys.executable, str(TESTS / "check_receipt_parity.py"), str(script)], check=True)


if __name__ == "__main__":
    main()
