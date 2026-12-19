"""The Windows launcher stays usable for people who never open a terminal."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cmd_files_are_plain_ascii_with_crlf_and_call_start_ps1() -> None:
    for name, extra in (("start.cmd", "pause"), ("shortcut.cmd", "-Shortcut")):
        raw = (ROOT / name).read_bytes()
        raw.decode("ascii")
        assert b"\n" not in raw.replace(b"\r\n", b"")
        assert b"start.ps1" in raw and extra.encode() in raw


def test_start_ps1_keeps_czech_text_and_the_server_port_setting() -> None:
    raw = (ROOT / "start.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "without the BOM Windows PowerShell garbles Czech"
    text = raw.decode("utf-8-sig")
    assert "Toto okno nezavírej" in text
    assert "GARMIN_ROUTES_PORT" in text
    settings = (ROOT / "src/garmin_routes/api/settings.py").read_text(encoding="utf-8")
    assert 'settings_config("GARMIN_ROUTES_")' in settings.replace("'", '"').replace(" ", "")
    assert "port:" in settings
