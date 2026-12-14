"""Run the acceptance criteria of docs/ACCEPTANCE.md and say whether the app is done.

uv run python -m garmin_routes.tools.acceptance
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs" / "ACCEPTANCE.md"
ROW = re.compile(r"^\| (AC-\d+) \| (.+?) \| (\S+?)::(.+?) \|$", re.MULTILINE)


def parse_criteria(text: str) -> list[tuple[str, str, str, str]]:
    """(id, criterion, test file, test name) for every row of the table."""
    return ROW.findall(text)


def python_results(names: list[tuple[str, str]]) -> dict[tuple[str, str], bool]:
    ids = [f"{path}::{name}" for path, name in names]
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rA", "--no-header", *ids],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    passed = {
        line.split(" ", 1)[1].strip().replace("\\", "/")
        for line in proc.stdout.splitlines()
        if line.startswith("PASSED ")
    }
    return {(path, name): f"{path}::{name}" in passed for path, name in names}


def web_results(names: list[tuple[str, str]]) -> dict[tuple[str, str], bool]:
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not names or not npx:
        return {key: False for key in names}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "vitest.json"
        subprocess.run(
            [npx, "vitest", "run", "--reporter=json", f"--outputFile={out}"],
            cwd=ROOT / "web",
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            data = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {key: False for key in names}
    ok = {
        t["title"]
        for f in data.get("testResults", [])
        for t in f.get("assertionResults", [])
        if t.get("status") == "passed"
    }
    return {(path, name): name in ok for path, name in names}


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        # Czech output must not crash on a cp1252 console or a redirected pipe on Windows.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    rows = parse_criteria(DOC.read_text(encoding="utf-8"))
    py = [(path, name) for _, _, path, name in rows if path.endswith(".py")]
    web = [(path, name) for _, _, path, name in rows if not path.endswith(".py")]
    results = {**python_results(py), **web_results(web)}

    failed = 0
    for cid, text, path, name in rows:
        ok = results[(path, name)]
        failed += not ok
        print(f"{'OK ' if ok else 'CHYBA'} {cid}  {text}")
    print()
    if failed:
        print(f"NENÍ HOTOVO: {failed} z {len(rows)} kritérií neprošlo.")
        return 1
    print(f"HOTOVO: všech {len(rows)} kritérií prošlo.")
    print("Ještě projdi ruční kontrolu na konci docs/ACCEPTANCE.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
