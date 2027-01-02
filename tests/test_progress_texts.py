"""What a job or a map build says while it works is read by the user, so it is Czech."""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "garmin_routes"
CALLS = {
    "progress_cb",
    "report",
    "write_tile_status",
    "JobStatus",
    "DataBuildResponse",
    "TileCacheStatus",
}
ENGLISH = re.compile(
    r"\b(the|of|for|with|map|tiles?|cache|graph|green|area|ready|route|loops?|build|failed|"
    r"first|already|scanned|[a-z]+ing)\b",
    re.IGNORECASE,
)
# TODO: the planner's own progress ("Searching ... loops") is still English.
NOT_YET = {"loops.py"}


def _texts(call: ast.Call) -> list[str]:
    """The literal texts among the arguments; names inside {} of an f-string are not texts."""
    found: list[str] = []
    todo: list[ast.AST] = [*call.args, *(k.value for k in call.keywords)]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
        elif isinstance(node, ast.JoinedStr | ast.IfExp):
            todo += [n for n in ast.iter_child_nodes(node) if not isinstance(n, ast.Compare)]
    return [text for text in found if " " in text.strip()]


def test_progress_texts_are_czech() -> None:
    seen, english = 0, []
    for path in sorted(SRC.rglob("*.py")):
        if path.name in NOT_YET:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in CALLS:
                continue
            for text in _texts(node):
                seen += 1
                if ENGLISH.search(text):
                    english.append(f"{path.name}:{node.lineno}: {text}")
    assert seen > 30, "the scan finds the texts"
    assert english == []
