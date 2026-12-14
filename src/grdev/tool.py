"""psdev: develop with Claude without watching terminals.

The loop:
  1. Claude sends a patch (<project>_patch_*.zip). Inside is PSDEV_PATCH.json: which phase it belongs to,
     what it does, what to run to test it and what Claude needs back.
  2. You download it and run `uv run psdev apply` (or nothing at all with `psdev watch` running: it notices new
     patches in Downloads by itself). psdev unpacks it, tells you what it is, and starts its test plan hidden in the
     background (no windows; it goes on when PowerShell is closed).
  3. When the plan ends, a Windows notification and a message box say what finished, how it went, which phase it
     belongs to, and which file to send to Claude. The file (pro_claude_*.zip) is already in Downloads/pro_claude_ps:
     the log package with HANDOFF.md (the summary for Claude), report.md, prompts and the raw logs. The same message
     waits in `uv run psdev inbox` and is printed by every psdev command until you clear it.

Commands:
  uv run psdev apply           unpack new patches from Downloads (each once, oldest first) and start their plans;
                               while a plan still runs, the patch waits in a queue and goes on by itself after it
  uv run psdev again           start the plan of the last patch again
  uv run psdev watch [--background]   apply new patches as they arrive; autostart on/off starts it at login
  uv run psdev check           tests, lint, web tests and build in the background
  uv run psdev run NAME -- CMD...     any command in the background
  uv run psdev status          what runs and what ended
  uv run psdev inbox [--clear] what is waiting to be sent to Claude
  uv run psdev summary         short report of runs not reported yet (text to paste)
  uv run psdev tail RUN / stop RUN
  uv run psdev pack            the log package now (the project's own pack command, or psdev's zip of its logs)
  uv run psdev clean           remove caches and build output (__pycache__, .pytest_cache, .ruff_cache, web/dist)
  uv run psdev zip             the project's source as one zip in Downloads/<outbox>: what git would keep, without
                               private data (.env, the project's private folders) - to hand the project on; with
                               the dev tool, uv.lock, web/package-lock.json and OBNOVA.md (how to bring it back
                               on another PC with nothing but uv and Node)
      --history                + the whole git history as <project>.bundle (git clone works without GitHub)
      --check                  then unpack it into a temporary folder, `uv sync`, run the tests, delete the folder
One queue for every project on this computer (psdev, msdev, mradev...): each run - a patch's plan, check, run,
again, accept - waits for the older runs of all projects before its first step (`status`: what it waits for), so
two projects' tests never fight over the CPU and their results come one after another. Patches never touch another
project's files; the queue only keeps the machine calm. DEVTOOLS_SHARED_QUEUE=0 runs the projects side by side.
Only the standard library: psdev works even when a patch broke the app's imports.

The same tool serves every project, under the project's own name: copy the folder src/psdev into another project
as src/<x>dev (msdev for mail_story, ...), add `<x>dev = "<x>dev.tool:main"` to its [project.scripts], and it is
`uv run <x>dev ...` there with the same workflow; it names itself after its package and reads [tool.<x>dev].
A project names itself in its pyproject.toml (all keys optional; the defaults are product_search's):

  [tool.psdev]
  project = "my_tool"                          patches are my_tool_patch_*.zip; manifests name this project
  packages = ["my_tool", "psdev"]              its packages under src/ (a patch adding another one is foreign)
  outbox = "pro_claude_ms"                     Downloads/<outbox>: what goes back to Claude
  pack = []                                    command that packs the logs (+ --out, --prefix, --handoff); [] = psdev's
  accept = []                                  acceptance test command; [] = none
  server = "uv run my-tool serve"              how to start the app so that it does not lock its own launcher
  private = [".my_tool"]                       never in `psdev zip` (besides .env*, .devlog, .git, .venv, ...)
  zip_check = ["uv", "run", "pytest", "-q"]    what `psdev zip --check` runs in the unpacked copy
  restore = ["Postgres: docker compose up -d"] extra manual steps for OBNOVA.md (keys, database, private folders)
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

# the tool's own name is its package's: psdev here, msdev when copied into mail_story as src/msdev, ...
TOOL = next((n for n in ((__package__ or "").split(".")[0], __name__.split(".")[0]) if n and n != "__main__"),
            "psdev")  # fmt: skip


def _t(text: str) -> str:
    """Text for the user with the tool's own name (the texts below say psdev)."""
    return text.replace("psdev", TOOL) if TOOL != "psdev" else text


def print(*args: object, **kw: object) -> None:  # noqa: A001 - every message of the tool says its own name
    import builtins

    builtins.print(*(_t(a) if isinstance(a, str) else a for a in args), **kw)  # type: ignore[arg-type]

PATCH_GLOB = "product_search_patch_*.zip"
PROJECT = "product_search"  # a patch's manifest may say whose it is ("project"); another's is never unpacked here
# src/<package>/...: a patch adding another package belongs elsewhere. aliscp is the project's own tool for the
# shops the app cannot read (like psdev it lives next to the app and the app never imports it)
# the app, its tools, and the general libraries it is being split into (docs: physical architecture) under src/
# Names: a distribution and its command use a hyphen (product-search), its import package the same words with an
# underscore (product_search).
OWN_PACKAGES = {"product_search", "psdev", "aliscp", "observe", "polite_fetch", "fact_reader",
                "task_clock"}  # fmt: skip
MANIFEST = "PSDEV_PATCH.json"
IMPORTANT = re.compile(r"(?i)(traceback|error|exception|failed|failures|warning:|assert|refused|timeout|neodpov|chyb)")
NOISE = re.compile(r"_ProactorBasePipeTransport|_call_connection_lost|self\._sock\.shutdown|handle: <Handle")
TAIL_LINES = 12
IMPORTANT_LINES = 15
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: console programs run without opening a window
NEW_GROUP = 0x00000200  # CREATE_NEW_PROCESS_GROUP: Ctrl+C in the terminal does not reach it
BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB: survives closing the terminal
WATCH_EVERY_S = 10
HEARTBEAT = "heartbeat"  # the runner rewrites it every HEARTBEAT_S while it lives (steps and the handoff)
HEARTBEAT_S = float(os.environ.get("PSDEV_HEARTBEAT_S") or 5)
# a heartbeat older than this means the runner died; never under 30 s: a laptop busy with pytest delayed a 0.5 s
# heartbeat past 3 s and the queue unpacked a patch under a running plan
STALE_MIN_S = 30.0


def _stale_after() -> float:
    return max(HEARTBEAT_S * 6, STALE_MIN_S)
QUEUE_EVERY_S = 15  # a queued patch looks this often whether the running plans ended


# ---------- one queue for all projects on this computer ----------
# Every project's tool (psdev, msdev, mradev...) registers its running plans in one folder of the user's home, and
# none starts a plan while a plan of any project runs: tests of two projects never fight over the CPU, ports or
# Downloads, and their results come one after another. GLOBAL_TURN guards the moment of starting.


def global_dir() -> Path:
    """~/.devtools (PSDEV_GLOBAL_DIR overrides it: tests)."""
    d = Path(os.environ.get("PSDEV_GLOBAL_DIR") or Path.home() / ".devtools")
    (d / "runs").mkdir(parents=True, exist_ok=True)
    return d


def shared_queue() -> bool:
    """DEVTOOLS_SHARED_QUEUE=0: the projects run side by side (each keeps its own queue). Default: one queue."""
    return os.environ.get("DEVTOOLS_SHARED_QUEUE", "1").strip().lower() not in ("0", "no", "off", "false")


def register(root: Path, run: Path) -> None:
    _write(global_dir() / "runs" / f"{PROJECT}--{run.name}.json",
           {"project": PROJECT, "root": str(root), "run": str(run), "started": time.time()})  # fmt: skip


def others_busy(root: Path) -> list[str]:
    """Plans of other projects on this computer that still run ("project: run"). A record whose runner ended or
    died is removed here. With the shared queue off: none."""
    if not shared_queue():
        return []
    out = []
    for f in (global_dir() / "runs").glob("*.json"):
        rec = _read(f, {})
        run = Path(str(rec.get("run") or ""))
        if not rec or Path(str(rec.get("root") or "")).resolve() == root.resolve():
            continue
        if _record_alive(rec):
            out.append(f"{rec.get('project')}: {run.name}")
        else:
            f.unlink(missing_ok=True)
    return out


@contextlib.contextmanager
def global_turn(wait_s: float = 120.0):  # noqa: ANN201
    """The right to start a plan on this computer, one tool at a time: a lock file made in one step. A lock older
    than wait_s is from a tool that died: taken over."""
    lock = global_dir() / "start.lock"
    end = time.time() + wait_s
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > wait_s:
                    lock.unlink(missing_ok=True)
                    continue
            if time.time() > end:
                lock.unlink(missing_ok=True)
                continue
            time.sleep(0.2)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def _record_alive(rec: dict) -> bool:
    run = Path(str(rec.get("run") or ""))
    try:
        hb = run / HEARTBEAT
        return hb.read_text(encoding="utf-8") != "done" and time.time() - hb.stat().st_mtime < _stale_after()
    except OSError:  # no heartbeat yet: a run that has just started
        return time.time() - float(rec.get("started") or 0) < _stale_after()


def ahead_of(run: Path) -> list[str]:
    """Runs of any project on this computer registered before this one that still live ("project: run"): every
    run - a patch's plan, check, run, again, accept - takes its turn in the order it was started. The run's own
    record is found by its folder (two projects may name a run alike)."""
    recs = [(f, _read(f, {})) for f in sorted((global_dir() / "runs").glob("*.json"))]
    if not shared_queue():  # each project on its own: only this project's older runs
        recs = [(f, rec) for f, rec in recs if f.stem.startswith(f"{PROJECT}--")]
    here = str(run.resolve())
    mine = next(((f, r) for f, r in recs if r and str(Path(str(r.get("run") or "")).resolve()) == here), None)
    if mine is None:
        return []
    key = (float(mine[1].get("started") or 0), mine[0].stem)
    out = []
    for f, rec in recs:
        if not rec or f == mine[0] or (float(rec.get("started") or 0), f.stem) >= key:
            continue
        if _record_alive(rec):
            out.append(f"{rec.get('project')}: {Path(str(rec.get('run'))).name}")
    return out


def waiting_for(root: Path) -> list[str]:
    """What a new plan of this project waits for: its own running plans, then those of the other projects."""
    return [r.name for r in busy_runs(root)] + others_busy(root)


PACK_CMD = ["uv", "run", "product-search", "logs", "pack"]
ACCEPT_CMD = ["uv", "run", "product-search", "accept"]
SERVER_CMD = "uv run python -m product_search.api.main"
# never in `psdev zip`: private data and what must never leave this computer ([tool.psdev] private replaces it)
PRIVATE = [".mail_story", ".aliscp", "reach.json", "parts_q.json", "src/aliscp/wafer_session.py",
           "src/aliscp/session_cookies.py"]  # fmt: skip
ALWAYS_OUT = {".git", ".venv", "node_modules", "dist", "__pycache__", ".pytest_cache", ".ruff_cache", ".devlog",
              ".mypy_cache", ".tmp", ".claude"}  # fmt: skip
ZIP_CHECK = ["uv", "run", "pytest", "-q", "-x", "-p", "no:cacheprovider"]
RESTORE = ["Databáze: Docker Desktop, pak `docker compose up -d` (Postgres). Bez Dockeru: v .env "
           "PRODUCT_SEARCH_DATABASE_URL=sqlite:///product_search.db",
           "Klíče: soubor .env se nepřenáší; vytvoř ho podle .env.example a klíče vlož ručně.",
           "Soukromé složky (.aliscp, profil Chromu chrome-aliscp) se nepřenáší: přenes je ručně, nebo začni bez nich."]
LOCKS = ("uv.lock", "web/package-lock.json", "package-lock.json")
CACHES = ("__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache")


def configure(root: Path) -> None:
    """The project's own names from [tool.psdev] in its pyproject.toml (see the top of this file); without the
    table everything stays as it is for product_search."""
    global PATCH_GLOB, PROJECT, OWN_PACKAGES, OUTBOX, PACK_CMD, ACCEPT_CMD, SERVER_CMD, PRIVATE, ZIP_CHECK, RESTORE  # noqa: PLW0603,E501
    import tomllib

    try:
        cfg = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get(TOOL)
    except (OSError, ValueError):
        cfg = None
    if not isinstance(cfg, dict):
        return
    PROJECT = str(cfg.get("project") or PROJECT)
    PATCH_GLOB = f"{PROJECT}_patch_*.zip"
    OWN_PACKAGES = set(cfg.get("packages") or {PROJECT, TOOL})
    OUTBOX = str(cfg.get("outbox") or OUTBOX)
    PACK_CMD = [str(x) for x in cfg.get("pack", PACK_CMD)]
    ACCEPT_CMD = [str(x) for x in cfg.get("accept", ACCEPT_CMD)]
    SERVER_CMD = str(cfg.get("server") or SERVER_CMD)
    PRIVATE = [str(x) for x in cfg.get("private", PRIVATE)]
    ZIP_CHECK = [str(x) for x in cfg.get("zip_check", ZIP_CHECK)]
    RESTORE = [str(x) for x in cfg.get("restore", RESTORE)]


# ---------- places ----------


def _has_table(pyproject: Path) -> bool:
    try:
        return f"[tool.{TOOL}]" in pyproject.read_text(encoding="utf-8")
    except OSError:
        return False


def project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        pyproject = d / "pyproject.toml"
        if pyproject.is_file() and (_has_table(pyproject) or (d / "src" / "product_search").is_dir()):
            return d
    raise SystemExit("psdev: spusť ho ve složce projektu (tam, kde je pyproject.toml s [tool.psdev])")


def devlog(root: Path) -> Path:
    d = root / ".devlog"
    d.mkdir(exist_ok=True)
    return d


def downloads() -> Path:
    """The user's Downloads; PSDEV_DOWNLOADS overrides it (tests: their plans run in detached processes, where a
    monkeypatch does not reach, and must never drop a zip into the real folder)."""
    return Path(os.environ["PSDEV_DOWNLOADS"]) if os.environ.get("PSDEV_DOWNLOADS") else Path.home() / "Downloads"


OUTBOX = "pro_claude_ps"  # Downloads/pro_claude_ps: packages for Claude from this project, apart from patches


def outbox() -> Path:
    d = downloads() / OUTBOX
    d.mkdir(parents=True, exist_ok=True)
    return d


STOP_FLAG = "STOP"
STEP_TIMEOUT_S = 90 * 60  # one plan step at most (a step may set "timeout_s"); a stuck one fails, the plan goes on


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for _ in range(40):  # Windows: a reader holding the file open makes the replace fail for a moment
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.05)
    tmp.replace(path)


def _runs(root: Path) -> list[Path]:
    return sorted((p for p in devlog(root).iterdir() if (p / "meta.json").is_file()), key=lambda p: p.name)


def _find(root: Path, name: str | None) -> Path:
    runs = _runs(root)
    if not runs:
        raise SystemExit("psdev: zatím žádné běhy")
    if name is None:
        return runs[-1]
    hits = [r for r in runs if r.name == name or r.name.endswith(f"-{name}") or name in r.name]
    if not hits:
        raise SystemExit(f"psdev: běh {name} neexistuje (psdev status)")
    return hits[-1]


# ---------- hidden processes ----------


def _spawn(args: list[str], cwd: Path, log: Path | None = None, env: dict | None = None) -> subprocess.Popen:
    """A process without a window that lives on when the terminal closes."""
    out = open(log, "ab") if log else subprocess.DEVNULL  # noqa: SIM115 - the child owns it
    kw: dict = {"cwd": cwd, "stdin": subprocess.DEVNULL, "stdout": out, "stderr": out, "env": env}
    if os.name == "nt":
        try:
            return subprocess.Popen(args, creationflags=NO_WINDOW | NEW_GROUP | BREAKAWAY, **kw)
        except OSError:  # the terminal's job does not allow breaking away
            return subprocess.Popen(args, creationflags=NO_WINDOW | NEW_GROUP, **kw)
    return subprocess.Popen(args, start_new_session=True, **kw)


def _which(cmd: list[str]) -> list[str]:
    exe = shutil.which(cmd[0])
    return [exe, *cmd[1:]] if exe else cmd


# ---------- notifications ----------


def _ps(script: str) -> list[str]:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded]


def notify(root: Path, title: str, text: str) -> None:
    """A Windows notification (stays in the notification centre) and a message box that waits until it is closed;
    on Linux notify-send. Never fails the caller."""
    title, text = _t(title), _t(text)
    if os.environ.get("PSDEV_NO_NOTIFY"):  # tests
        return
    cfg = _read(devlog(root) / "psdev.json", {})
    with contextlib.suppress(Exception):
        if os.name == "nt":
            esc = (title.replace("&", "&amp;").replace("<", "&lt;"), text.replace("&", "&amp;").replace("<", "&lt;"))
            toast = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml(@'
<toast duration="long"><visual><binding template="ToastGeneric"><text>{esc[0]}</text><text>{esc[1][:500]}</text>
</binding></visual></toast>
'@)
$app = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
  [Windows.UI.Notifications.ToastNotification]::new($x))"""
            if cfg.get("toast", True):
                _spawn(_ps(toast), root)
            if cfg.get("popup", True):
                box = (
                    "Add-Type -AssemblyName PresentationFramework\n"
                    f"[System.Windows.MessageBox]::Show(@'\n{text}\n'@, @'\n{title}\n'@) | Out-Null"
                )
                _spawn(_ps(box), root)
        elif shutil.which("notify-send"):
            _spawn(["notify-send", title, text[:500]], root)


def inbox_add(root: Path, title: str, text: str) -> None:
    title, text = _t(title), _t(text)
    items = _read(devlog(root) / "inbox.json", [])
    items.append({"at": datetime.now().isoformat(timespec="minutes"), "title": title, "text": text})
    _write(devlog(root) / "inbox.json", items[-20:])


INBOX_SHOWN = 3  # every psdev command repeats only the newest waiting items; `psdev inbox` lists them all


def inbox_lines(root: Path, newest: int | None = None) -> list[str]:
    items = _read(devlog(root) / "inbox.json", [])
    out = []
    shown = items[-newest:] if newest else items
    if len(items) > len(shown):
        out.append(f"📬 (+{len(items) - len(shown)} starších: uv run psdev inbox)")
    for it in shown:
        out += [f"📬 {it['at']}: {it['title']}", *[f"   {ln}" for ln in it["text"].splitlines()]]
    return out


# ---------- patches ----------


def _manifest(z: Path) -> dict:
    with zipfile.ZipFile(z) as zf:
        if MANIFEST in zf.namelist():
            try:
                return json.loads(zf.read(MANIFEST).decode("utf-8"))
            except ValueError:
                return {}
    return {}


def foreign(names: list[str], manifest: dict | None) -> str | None:
    """Why a patch is not this project's, or None: its manifest names another project, or it names none and
    brings a package this project does not have under src/ (another app's code, which overwrote pyproject.toml here
    once). A patch whose manifest names this project is ours, new packages included."""
    project = (manifest or {}).get("project")
    if project and project != PROJECT:
        return f"project: {project}"
    if project == PROJECT:  # the patch says it is ours: it may bring a new package of this project (a new library)
        return None
    pkgs = sorted({Path(n).parts[1] for n in names if len(Path(n).parts) > 2 and Path(n).parts[0] == "src"}
                  - OWN_PACKAGES)  # fmt: skip
    return f"src/{', src/'.join(pkgs)}" if pkgs else None


def apply(root: Path, folder: Path, limit: int | None = None) -> list[str]:
    """Unpack patch zips not applied yet, oldest first; refuses paths leaving the project (zip slip). The patch's
    PSDEV_PATCH.json is kept in .devlog/patches/, not in the project."""
    seen_file = devlog(root) / "applied.json"
    done = []
    for found in sorted(folder.glob(PATCH_GLOB), key=lambda p: p.stat().st_mtime):
        if limit is not None and len([d for d in done if "přeskočeno" not in d]) >= limit:
            break  # the rest wait for their own turn in the queue
        seen = _read(seen_file, {})  # read again for each zip: another process may have taken one meanwhile
        key = f"{found.name}:{found.stat().st_size}:{int(found.stat().st_mtime)}"
        if key in seen:
            continue
        z = _claim(root, found)
        if z is None:  # another psdev (a second watcher, `psdev apply` by hand) took this zip first
            continue
        try:
            with zipfile.ZipFile(z) as zf:
                names = [n for n in zf.namelist() if n != MANIFEST]
            other = foreign(names, _manifest(z))
            if other:  # another project's patch with our prefix: back to Downloads (closed: Windows moves no open file)
                _unclaim(z, found)
                seen[key] = datetime.now().isoformat(timespec="seconds")
                _write(seen_file, seen)
                done.append(f"{found.name} přeskočeno: patch pro jiný projekt ({other})")
                continue
            with zipfile.ZipFile(z) as zf:
                for name in names:
                    target = (root / name).resolve()
                    if root.resolve() not in target.parents:
                        raise SystemExit(f"psdev: {found.name} obsahuje cestu mimo projekt: {name}")
                zf.extractall(root, members=names)
        except BaseException:
            _unclaim(z, found)
            raise
        manifest = _manifest(z)
        removed = remove_listed(root, (manifest or {}).get("delete") or [])
        if manifest:
            patches = devlog(root) / "patches"
            patches.mkdir(exist_ok=True)
            _write(patches / f"{z.stem}.json", {**manifest, "zip": z.name, "applied": time.time()})
        seen = _read(seen_file, {})
        seen[key] = datetime.now().isoformat(timespec="seconds")
        _write(seen_file, seen)
        done.append(f"{found.name} ({len(names)} souborů" + (f", smazáno {removed}" if removed else "") + ")")
        with contextlib.suppress(OSError):  # applied: its plan stays in .devlog/patches (psdev again)
            z.unlink()
    return done


def _claim(root: Path, z: Path) -> Path | None:
    """Take a patch zip for this process alone: it is moved out of Downloads in one step, so two processes
    that see it at once never both apply it and start its plan twice. None: someone else has taken it. On
    another drive (a move cannot be one step there) the zip is used where it is."""
    claimed = devlog(root) / "claimed"
    claimed.mkdir(parents=True, exist_ok=True)
    target = claimed / z.name
    try:
        os.replace(z, target)
    except FileNotFoundError:
        return None
    except PermissionError:  # Windows: still being downloaded, or opened by the other process right now
        return None
    except OSError:
        return z if z.exists() else None
    return target


def release_claimed(root: Path, folder: Path) -> int:
    """Zips a process took and never finished (it died): back to Downloads, to be applied as usual. Called only
    by the one watcher when it starts, so no live process loses its zip."""
    count = 0
    for z in (devlog(root) / "claimed").glob(PATCH_GLOB) if (devlog(root) / "claimed").is_dir() else []:
        with contextlib.suppress(OSError):
            os.replace(z, folder / z.name)
            count += 1
    return count


def _unclaim(z: Path, back: Path) -> None:
    """Put a zip that was not applied back where it was found."""
    if z != back:
        with contextlib.suppress(OSError):
            os.replace(z, back)


def remove_listed(root: Path, paths: list[str]) -> int:
    """Files and folders a patch removes (its manifest's "delete"); only inside the project's src/, web/src/,
    tests/ and data folders, never .env, .devlog or anything outside."""
    import shutil

    allowed = [root / "src", root / "web" / "src", root / "tests"]
    count = 0
    for rel in paths:
        target = (root / rel).resolve()
        if not any(a.resolve() in target.parents for a in allowed) or not target.exists():
            continue
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        count += 1
    return count


def last_manifest(root: Path) -> dict | None:
    folder = devlog(root) / "patches"
    files = sorted(folder.glob("*.json"), key=lambda p: _read(p, {}).get("applied", 0)) if folder.is_dir() else []
    return _read(files[-1], None) if files else None


def newest_zip_manifest(folder: Path) -> dict | None:
    """The plan of the newest patch in Downloads (when it was unpacked by an older psdev that kept no record)."""
    for z in sorted(folder.glob(PATCH_GLOB), key=lambda p: p.stat().st_mtime, reverse=True):
        if m := _manifest(z):
            return {**m, "zip": z.name}
    return None


def running_run(root: Path, name: str) -> Path | None:
    """A run of this name that is still going (its runner process is alive)."""
    slug = re.sub(r"[^a-z0-9_-]", "-", name.lower())
    for run in reversed(_runs(root)):
        meta = _read(run / "meta.json", {})
        for _ in range(40):  # Windows: the runner may be replacing meta.json at this very moment
            if meta:
                break
            time.sleep(0.05)
            meta = _read(run / "meta.json", {})
        if not meta:  # still unreadable: the folder name and a fresh heartbeat decide
            if re.search(rf"-{re.escape(slug)}(-\d+)?$", run.name) and _lives(run, {}):
                return run
            continue
        if meta.get("name") != name or meta.get("state") not in ("starting", "queued", "running", "stopping"):
            continue
        fresh = meta.get("state") == "starting" and time.time() - float(meta.get("started") or 0) < 300
        if fresh or _lives(run, meta):  # heartbeat (pids are unreliable on Windows); a slow start counts too
            return run
    return None


def busy_runs(root: Path) -> list[Path]:
    """Runs still going (their runner process is alive): patch plans, checks, acceptance tests - also a run whose
    steps ended but whose runner still packs the zip for Claude (its last half hour; an older pid may be reused)."""
    out = []
    for run in _runs(root)[-30:]:
        meta = _read(run / "meta.json", {})
        going = meta.get("state") in ("starting", "queued", "running", "stopping")
        try:  # the runner's heartbeat: fresh = it lives; "done" or stale = it ended (or died when the laptop slept)
            hb = run / HEARTBEAT
            if hb.read_text(encoding="utf-8") != "done" and time.time() - hb.stat().st_mtime < _stale_after():
                out.append(run)
            continue
        except OSError:
            pass  # no heartbeat yet (just started) or a run of an older psdev: the pid decides
        packing = not going and time.time() - float(meta.get("ended") or 0) < 1800
        if (going and time.time() - float(meta.get("started") or 0) < 60 and meta.get("state") == "starting") or (
                (going or packing) and _alive(meta.get("runner_pid"))):  # fmt: skip
            out.append(run)
    return out


def queued(root: Path) -> dict | None:
    """The waiting patch queue (a background process), when there is one."""
    q = _read(devlog(root) / "queue.json", {})
    return q if q and _alive(q.get("pid")) else None


def enqueue(root: Path, folder: Path, waits: list[Path] | list[str]) -> dict:
    """New patches wait until the running plans end (one thing at a time: a patch's files changing under running
    tests, or two plans hammering the same shops, spoil both). A background process applies them then."""
    if q := queued(root):
        return q
    proc = _spawn([sys.executable, "-m", f"{TOOL}.tool", "_queued", str(root), str(folder)], root,
                  devlog(root) / "queue.log")  # fmt: skip
    q = {"pid": proc.pid, "since": time.time(), "waits": [getattr(r, "name", str(r)) for r in waits],
         "folder": str(folder)}
    _write(devlog(root) / "queue.json", q)
    return q


def _queued(root: Path, folder: Path) -> None:
    """The queue process: waits for the running plans, then unpacks the new patches and starts the newest plan."""
    try:
        every = float(os.environ.get("PSDEV_QUEUE_EVERY_S") or QUEUE_EVERY_S)
        while True:
            while waiting_for(root):  # its own plans and those of every other project on this computer
                time.sleep(every)
            with global_turn():
                if waiting_for(root):
                    continue
                done = apply(root, folder)
                m = last_manifest(root) if done else None
                run = start_plan(root, m) if m else None
            break
        if run is not None and m:
            notify(root, f"{PROJECT}: {m.get('title', run.name)}",
                   f"Předchozí plán doběhl, patch je rozbalený a jeho testy běží na pozadí ({run.name}).")  # fmt: skip
    finally:
        q = _read(devlog(root) / "queue.json", {})
        if q.get("pid") == os.getpid():
            (devlog(root) / "queue.json").unlink(missing_ok=True)


def accept_manifest(quick: bool = False, draft: bool = False) -> dict:
    """`psdev accept`: the acceptance test as a plan, so it ends like a patch (notification, zip for Claude)."""
    cmd = [*ACCEPT_CMD] + (["--quick"] if quick else []) + (["--draft"] if draft else [])
    return {"id": "accept", "phase": "Ověření celé aplikace", "title": "Akceptační test",
            "summary_cs": "Celá aplikace naostro: plán z cíle, tipy, hledání v obchodech, obchody domén, katalogy, "
                          "mapy OSM, sestavy, úlohy a problémy za běhu. U každé fáze ok / varování / selhání.",
            "plan": [[{"id": "accept", "cmd": cmd}]],
            "send_cs": "Pošli celý zip. Claude z něj pozná, které fáze fungují a co je potřeba opravit, než se "
                       "přidá další funkce."}  # fmt: skip


def start_plan(root: Path, manifest: dict) -> Path:
    """The patch's test plan in the background; at the end the handoff for Claude (HANDOFF.md, the package).
    A plan already running is not started twice (two grows at once would double the load on every shop)."""
    if (busy := running_run(root, manifest.get("id") or "patch")) is not None:
        print(f"psdev: plán {busy.name} už běží, druhý se nespouští (zastavit: uv run psdev stop {busy.name})")
        return busy
    plan = manifest.get("plan") or [[{"id": "check-placeholder", "cmd": []}]]
    lanes = [[{**s, "cwd": str(root / s["cwd"]) if s.get("cwd") else None} for s in lane] for lane in plan]
    return start(root, manifest.get("id") or "patch", lanes, handoff=manifest)


# ---------- runs ----------


def start(root: Path, name: str, lanes: list[list[dict]], handoff: dict | None = None) -> Path:
    """A hidden, detached run: lanes run at the same time, the steps of one lane one after another."""
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{re.sub(r'[^a-z0-9_-]', '-', name.lower())}"
    run = devlog(root) / stem
    for n in range(2, 100):  # two runs started within the same second get their own folders
        try:
            run.mkdir()
            break
        except FileExistsError:
            run = devlog(root) / f"{stem}-{n}"
    _write(run / "meta.json", {"name": name, "state": "starting", "started": time.time(), "lanes": lanes,
                               "handoff": handoff})  # fmt: skip
    with contextlib.suppress(OSError):
        register(root, run)
    proc = _spawn([sys.executable, "-m", f"{TOOL}.tool", "_runner", str(run)], root, run / "runner.log")
    meta = _read(run / "meta.json", {})
    if not _alive(meta.get("runner_pid")):  # the runner has not written its own pid yet
        meta["runner_pid"] = proc.pid
        _write(run / "meta.json", meta)
    return run


def _runner(run: Path) -> None:
    """The detached process: runs the lanes, keeps meta.json current, writes summary.txt, then the handoff."""
    import threading

    root = run.parent.parent
    meta = _read(run / "meta.json", {})
    meta["state"] = "running"
    # its own pid: the starter writes the pid of the process it spawned only after the spawn, and a runner that
    # read meta.json before that would otherwise overwrite it on every save (Windows: the plan then looked dead and
    # the same plan could start twice; on Windows the spawned pid may also be a launcher, not this interpreter)
    meta["runner_pid"] = os.getpid()
    lock = threading.Lock()

    done = threading.Event()

    def beat() -> None:  # "still here" for the queue: a file time, not a pid (Windows launchers, reused pids)
        while not done.is_set():
            with contextlib.suppress(OSError):
                (run / HEARTBEAT).write_text(str(time.time()), encoding="utf-8")
            done.wait(HEARTBEAT_S)
        with contextlib.suppress(OSError):
            (run / HEARTBEAT).write_text("done", encoding="utf-8")

    threading.Thread(target=beat, daemon=True).start()  # ends with this process, the handoff included

    def stopping() -> bool:
        """`psdev stop` (another process) creates the STOP file: a flag no meta.json write can overwrite."""
        if meta.get("state") in ("starting", "queued", "running") and (run / STOP_FLAG).exists():
            meta["state"] = "stopping"
        return meta.get("state") == "stopping"

    def save() -> None:
        with lock:
            stopping()  # never overwrite a stop request
            _write(run / "meta.json", meta)

    save()
    wait_turn(run, meta, save, stopping)
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "160",
           "PYTHONIOENCODING": "utf-8", "FORCE_COLOR": "0", "PSDEV_RUN": run.name}  # fmt: skip

    def lane(steps: list[dict]) -> None:
        for step in steps:
            if stopping() or not step.get("cmd"):
                step["state"] = "skipped"
                continue
            step["state"], step["started"] = "running", time.time()
            save()
            with open(run / f"{step['id']}.log", "wb") as out:
                try:
                    # own process group: psdev stop kills the step's tree, not this runner
                    kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
                    p = subprocess.Popen(_which(step["cmd"]), cwd=step.get("cwd") or root, stdin=subprocess.DEVNULL,
                                         stdout=out, stderr=subprocess.STDOUT, env=env, **kw)  # fmt: skip
                    step["pid"] = p.pid
                    save()
                    limit = float(step.get("timeout_s") or STEP_TIMEOUT_S)
                    try:
                        code = p.wait(timeout=limit)
                    except subprocess.TimeoutExpired:  # stuck (a server or an AI that never answers): end it
                        _kill_tree(p.pid)
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            p.wait(timeout=30)
                        out.write(f"\npsdev: krok nedoběhl za {limit / 60:.0f} min, ukončen\n".encode())
                        code = 124
                except OSError as exc:
                    out.write(f"psdev: nejde spustit {step['cmd'][0]}: {exc}\n".encode())
                    code = 127
            step["exit"], step["ended"] = code, time.time()
            step["state"] = "ok" if code == 0 else ("stopped" if stopping() else "failed")
            save()
            if code != 0 and step.get("stop_on_fail"):
                break

    threads = [threading.Thread(target=lane, args=(steps,)) for steps in meta["lanes"]]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    steps = [s for lane_ in meta["lanes"] for s in lane_ if s.get("cmd")]
    meta["state"] = "stopped" if meta.get("state") == "stopping" else (
        "ok" if all(s.get("state") == "ok" for s in steps) else "failed")  # fmt: skip
    meta["ended"] = time.time()
    save()
    (run / "summary.txt").write_text(summarize(run), encoding="utf-8")
    try:
        if meta.get("handoff") is not None and meta["state"] != "stopped":  # a run stopped on purpose: no package
            handoff(root, run, meta)
    finally:
        done.set()  # the queue may go on: steps and the zip for Claude are finished
        time.sleep(0.2)


def wait_turn(run: Path, meta: dict, save, stopping) -> None:  # noqa: ANN001
    """Before its first step a run waits for the older runs of every project on this computer (state "queued",
    "waits" says for which). `stop` ends the wait: the steps are then skipped."""
    every = float(os.environ.get("PSDEV_QUEUE_EVERY_S") or QUEUE_EVERY_S)
    since = time.time()
    while (ahead := ahead_of(run)) and not stopping():
        if meta.get("state") != "queued" or meta.get("waits") != ahead:
            meta["state"], meta["waits"] = "queued", ahead
            save()
        time.sleep(min(every, 2.0))
    if meta.pop("waits", None) is not None:
        meta["queued_s"] = round(time.time() - since, 1)
        if meta.get("state") == "queued":
            meta["state"] = "running"
        save()


def handoff(root: Path, run: Path, meta: dict) -> None:
    """What Claude needs: HANDOFF.md (what ran, for which phase, how it went), packed with the logs into
    Downloads/pro_claude_ps/pro_claude_<patch>_<time>.zip; then the notification and the inbox say what to send."""
    m = meta.get("handoff") or {}
    steps = [s for lane_ in meta["lanes"] for s in lane_ if s.get("cmd")]
    ok = sum(1 for s in steps if s.get("state") == "ok")
    title = m.get("title") or meta.get("name")
    lines = [f"# Pro Claude: {title}", "",
             f"- Fáze: {m.get('phase', '?')}", f"- Patch: {m.get('zip', '?')}",
             f"- Co dělá: {m.get('summary_cs', '')}",
             f"- Výsledek: {meta['state']} ({ok}/{len(steps)} kroků v pořádku, "
             f"{_dur(meta['ended'] - meta['started'])})", "", "## Kroky", ""]  # fmt: skip
    for s in steps:
        lines.append(f"- {s['id']}: {s.get('state')} (exit {s.get('exit')}), {' '.join(s['cmd'])}")
    lines += ["", "## Shrnutí", "", "```", summarize(run).rstrip(), "```", ""]
    if m.get("send_cs"):
        lines += ["## Co Claude potřebuje", "", m["send_cs"], ""]
    (run / "HANDOFF.md").write_text("\n".join(lines), encoding="utf-8")
    prefix = f"pro_claude_{re.sub(r'[^a-z0-9_-]', '-', str(m.get('id') or meta.get('name')).lower())}"
    target = None
    cmd = [*PACK_CMD, "--out", str(outbox()), "--prefix", prefix, "--handoff", str(run / "HANDOFF.md")]
    kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
    with contextlib.suppress(Exception):
        if not PACK_CMD:
            raise LookupError("the project has no pack command: psdev's own zip")
        res = subprocess.run(_which(cmd), cwd=root, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=900, **kw)  # fmt: skip
        found = re.search(r"Zabaleno: (.+\.zip)", res.stdout or "")
        target = Path(found.group(1).strip()) if found else None
    if target is None or not target.is_file():  # the app could not pack: psdev's own zip
        target = pack(root, everything=False, name=f"{prefix}_{datetime.now():%Y%m%d-%H%M%S}.zip",
                      extra={"HANDOFF.md": run / "HANDOFF.md"})  # fmt: skip
    for old in outbox().glob("pro_claude_*.zip"):  # only the newest waits for Claude: the older ones were sent
        if old.resolve() != target.resolve():
            with contextlib.suppress(OSError):
                old.unlink()
    verdict = "v pořádku" if meta["state"] == "ok" else "s chybami"
    text = (f"{title} ({m.get('phase', '?')}) doběhlo {verdict}: {ok}/{len(steps)} kroků. "
            f"Pošli Claudovi soubor {target.name} ze složky Downloads\\{OUTBOX} (přetáhni ho do chatu).")  # fmt: skip
    if locked(run):  # nothing ran: the user acts, Claude is not needed
        text = f"{title}: {_locked_hint()}"
    inbox_add(root, f"Hotovo: {title}", text + f"\nSoubor: {target}")
    notify(root, f"{PROJECT}: {title}", text)


def _dur(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    m, s = divmod(int(seconds), 60)
    return f"{m} min {s} s" if m else f"{s} s"


LOCKED = re.compile(r"(?i)(failed to remove file|cannot access the file|being used by another process|os error 32)")
def _locked_hint() -> str:
    return ("Aplikace běží a drží svůj spouštěč (uv ji kvůli změně pyproject.toml musí přeinstalovat): testy se "
            "nespustily, kód za tím není. Zastav server (Ctrl+C) a dej: uv run psdev again. Příště spouštěj server "
            f"příkazem {SERVER_CMD} – ten patchům nepřekáží.")


def locked(run: Path) -> bool:
    """A step failed because the running app holds its own .exe (Windows): nothing ran, the code is not at fault."""
    meta = _read(run / "meta.json", {})
    for s in (s for lane_ in meta.get("lanes", []) for s in lane_ if s.get("state") == "failed"):
        log = run / f"{s['id']}.log"
        with contextlib.suppress(OSError):
            if log.is_file() and LOCKED.search(log.read_text(encoding="utf-8", errors="replace")[-4000:]):
                return True
    return False


def summarize(run: Path) -> str:
    """The lines that matter: per step its state and time, the result line, problems, the end of the log."""
    meta = _read(run / "meta.json", {})
    out = [f"== {run.name}: {meta.get('state')} ({_dur((meta.get('ended') or time.time()) - meta['started'])})"]
    if meta.get("queued_s"):
        out.append(f"   z toho ve frontě za běhy jiných: {_dur(meta['queued_s'])}")
    if locked(run):
        out.append(f"!! {_locked_hint()}")
    for s in (s for lane_ in meta.get("lanes", []) for s in lane_ if s.get("cmd")):
        took = _dur((s.get("ended") or time.time()) - s["started"]) if s.get("started") else "-"
        cmd = " ".join(s["cmd"])
        out.append(f"-- {s['id']}: {s.get('state', 'waiting')} ({took}), exit {s.get('exit', '-')}: {cmd}")
        log = run / f"{s['id']}.log"
        if not log.is_file():
            continue
        lines = [ln.rstrip() for ln in log.read_text(encoding="utf-8", errors="replace").splitlines()]
        lines = [ln for ln in lines if ln.strip() and not NOISE.search(ln)]
        important, seen = [], set()
        for ln in lines[:-TAIL_LINES]:
            key = re.sub(r"\d+", "#", ln)[:120]
            if IMPORTANT.search(ln) and key not in seen:
                seen.add(key)
                important.append(ln[:240])
        if important:
            out.append(f"   důležité ({len(important)}):")
            out += [f"   ! {ln}" for ln in important[:IMPORTANT_LINES]]
        out.append("   konec logu:")
        out += [f"   | {ln[:240]}" for ln in lines[-TAIL_LINES:]]
    return "\n".join(out) + "\n"


# ---------- commands ----------


def check_lanes(root: Path) -> list[list[dict]]:
    web = str(root / "web")
    py = [{"id": "pytest", "cmd": ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"]},
          {"id": "ruff", "cmd": ["uv", "run", "ruff", "check", "src", "tests"]}]  # fmt: skip
    js = [{"id": "web-test", "cmd": ["npm", "test"], "cwd": web},
          {"id": "web-build", "cmd": ["npm", "run", "build"], "cwd": web}]  # fmt: skip
    return [py, js]


def status_lines(root: Path) -> list[str]:
    out = []
    for run in _runs(root)[-15:]:
        meta = _read(run / "meta.json", {})
        steps = [s for lane_ in meta.get("lanes", []) for s in lane_ if s.get("cmd")]
        done = sum(1 for s in steps if s.get("state") in ("ok", "failed", "skipped", "stopped"))
        state, ended = meta.get("state"), meta.get("ended")
        if state in ("running", "starting", "queued") and not _lives(run, meta):
            state = "přerušen (proces skončil bez výsledku: vypnutí, spánek nebo starší psdev)"
            ended = _last_sign(run)  # it stopped then, not now: the time must not keep growing
        took = _dur((ended or time.time()) - meta.get("started", time.time()))
        flag = "" if (run / ".reported").exists() else "  [nový]"
        line = f"{run.name}: {state}, kroky {done}/{len(steps)}, {took}{flag}"
        if state == "queued":
            line += "; čeká ve frontě na: " + ", ".join(meta.get("waits") or ["starší běh"])
        elif meta.get("queued_s"):
            line += f" (z toho {_dur(meta['queued_s'])} ve frontě)"
        out.append(line)
    if q := queued(root):
        out.append(f"ve frontě: nové patche čekají, až doběhne {', '.join(q.get('waits') or ['běžící plán'])}")
    watch = _read(devlog(root) / "watch.json", {})
    running = _alive(watch.get("pid"))
    others = others_busy(root)
    if others:
        out.append("na tomto počítači běží plán jiného projektu (nové patche počkají): " + ", ".join(others))
    out.append("hlídání nových patchů: " + ("běží" if running else "neběží (psdev watch --background)"))
    return out or ["zatím žádné běhy"]


def _lives(run: Path, meta: dict) -> bool:
    """The run's runner still lives: its heartbeat is fresh (or, for an older psdev without one, its pid lives)."""
    hb = run / HEARTBEAT
    try:
        fresh = time.time() - hb.stat().st_mtime < _stale_after()
    except OSError:  # no heartbeat yet: a runner that just started, or a run of an older psdev
        started = float(meta.get("started") or 0)
        return time.time() - started < 60 or _alive(meta.get("runner_pid"))
    for _ in range(5):  # Windows: the runner may be rewriting the file at this very moment (sharing violation)
        try:
            return fresh and hb.read_text(encoding="utf-8") != "done"
        except OSError:
            time.sleep(0.05)
    return fresh  # unreadable but recently written: the runner lives


def _last_sign(run: Path) -> float | None:
    """When an interrupted run last showed life: its newest file (heartbeat, meta.json or a step's log)."""
    times = [p.stat().st_mtime for p in run.iterdir() if p.is_file()] if run.is_dir() else []
    return max(times) if times else None


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        kw = {"creationflags": NO_WINDOW}
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, **kw)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    with contextlib.suppress(OSError):  # an ended child not yet reaped (a zombie) is not alive
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    return True


def stop(run: Path) -> None:
    (run / STOP_FLAG).write_text("stop", encoding="utf-8")  # first: the runner sees it before the step dies
    meta = _read(run / "meta.json", {})
    meta["state"] = "stopping"
    with contextlib.suppress(OSError):  # the runner may be writing it right now; the flag is what counts
        _write(run / "meta.json", meta)
    for s in (s for lane_ in meta.get("lanes", []) for s in lane_):
        if s.get("state") == "running" and s.get("pid"):
            _kill_tree(s["pid"])


def _kill_one(pid: int) -> None:
    """One process, not what it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def _kill_tree(pid: int) -> None:
    """A step and everything it started (its own process group / Windows tree)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=NO_WINDOW)  # fmt: skip
    else:
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(pid), signal.SIGTERM)


def clean(root: Path) -> list[str]:
    """Caches and build output, rebuilt by the next run: Python caches anywhere in the project (not inside .venv or
    node_modules), web/dist and vite's temporary folders. Never source, data, .devlog or installed packages."""
    import shutil

    gone: list[str] = []

    def drop(path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)
        gone.append(path.relative_to(root).as_posix())

    for dirpath, dirnames, _ in os.walk(root):
        here = Path(dirpath)
        for name in list(dirnames):
            if name in (".venv", "node_modules", ".git", ".devlog"):
                dirnames.remove(name)
            elif name in CACHES:
                drop(here / name)
                dirnames.remove(name)
    for rel in ("web/dist", "web/node_modules/.vite", "web/node_modules/.tmp"):
        if (root / rel).is_dir():
            drop(root / rel)
    return gone


def _private(rel: str) -> bool:
    """PRIVATE holds paths (a folder or a file, from the project root) and glob patterns (*, ?, [), matched against
    the whole path without regard to case, where * also crosses folders: "*.fit" anywhere, "routes*" at the top."""
    parts = rel.split("/")
    if ALWAYS_OUT & set(parts) or any(p.startswith(".env") and not p.endswith(".example") for p in parts):
        return True
    for pattern in (p.strip("/") for p in PRIVATE):
        if any(c in pattern for c in "*?["):
            if fnmatch.fnmatchcase(rel.lower(), pattern.lower()):
                return True
        elif rel == pattern or rel.startswith(pattern + "/"):
            return True
    return False


def project_files(root: Path) -> list[str]:
    """What `psdev zip` takes: the files git keeps (tracked and not ignored) when the project is a git repository,
    otherwise every file; in both cases without private data (PRIVATE, .env*, ALWAYS_OUT)."""
    files: list[str] = []
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
        res = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=root,
                             capture_output=True, timeout=60, **kw)  # fmt: skip
        if res.returncode == 0:
            files = [f for f in res.stdout.decode("utf-8", "replace").split("\0") if f]
    if not files:
        for dirpath, dirnames, names in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ALWAYS_OUT]
            files += [(Path(dirpath) / n).relative_to(root).as_posix() for n in names]
    return sorted(f for f in files if not _private(f) and (root / f).is_file())


def zip_files(root: Path) -> list[str]:
    """What the zip holds: the project's files, and always the dev tool and the lock files (a copy that installs
    exactly the same versions), even when git does not keep them."""
    files = set(project_files(root))
    files |= {rel for rel in LOCKS if (root / rel).is_file()}
    tool = Path(__file__).resolve().parent
    with contextlib.suppress(ValueError):
        rel_tool = tool.relative_to(root.resolve()).as_posix()
        files |= {f"{rel_tool}/{p.name}" for p in tool.glob("*.py")}
    return sorted(files)


def restore_text(root: Path, history: bool) -> str:
    """OBNOVA.md: how to bring the project back on another computer with nothing but uv and Node."""
    web = (root / "web" / "package.json").is_file()
    steps = [
        f"# Obnova projektu {PROJECT}",
        "",
        f"Zip udělal `uv run {TOOL} zip` {datetime.now():%Y-%m-%d %H:%M}. Obsahuje zdroj, jak ho drží git, bez "
        f"soukromých dat (.env, {', '.join(PRIVATE) or 'nic dalšího'}), a k tomu {TOOL}, uv.lock"
        + (" a web/package-lock.json" if web else "") + ".",
        "",
        "## Postup",
        "1. Rozbal zip a otevři složku projektu v terminálu.",
        "2. Nainstaluj uv: https://docs.astral.sh/uv/ (Windows: `winget install astral-sh.uv`)"
        + (" a Node.js LTS: https://nodejs.org (Windows: `winget install OpenJS.NodeJS.LTS`)." if web else "."),
        "3. `uv sync` (Python a balíčky přesně podle uv.lock).",
    ]
    if web:
        steps.append("4. `cd web` a `npm ci` (balíčky webu přesně podle package-lock.json).")
    n = 5 if web else 4
    steps += [f"{n}. Doplň, co se nepřenáší (níže „Ručně“).", f"{n + 1}. Spuštění: `{SERVER_CMD}`.",
              f"{n + 2}. Kontrola: `{' '.join(ZIP_CHECK)}`.", ""]
    if history:
        steps += ["## Historie gitu",
                  f"V zipu je `{PROJECT}.bundle` s celou historií. Obnova bez GitHubu:",
                  f"`git clone {PROJECT}.bundle {PROJECT}-git`, pak do té složky zkopíruj soubory, které git nedrží "
                  "(.env a soukromé složky).", ""]
    steps += ["## Ručně", *[f"- {r}" for r in RESTORE], ""]
    return "\n".join(steps)


def zip_project(root: Path, out: Path | None = None, history: bool = False) -> Path:
    """The project's source in one zip (to hand it on: another chat, another computer), with OBNOVA.md; with
    `history` also the whole git history as a bundle."""
    files = zip_files(root)
    target = (out or outbox()) / f"{PROJECT}_projekt_{datetime.now():%Y%m%d-%H%M%S}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            zf.write(root / rel, f"{root.name}/{rel}")
        zf.writestr(f"{root.name}/OBNOVA.md", restore_text(root, history))
        if history:
            with tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp) / f"{PROJECT}.bundle"
                kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
                res = subprocess.run(["git", "bundle", "create", str(bundle), "--all"], cwd=root,
                                     capture_output=True, timeout=600, **kw)  # fmt: skip
                if res.returncode != 0 or not bundle.is_file():
                    raise SystemExit(f"{TOOL}: git bundle selhal: {res.stderr.decode('utf-8', 'replace')[:300]}")
                zf.write(bundle, f"{root.name}/{PROJECT}.bundle")
    return target


def check_zip(target: Path, steps: list[list[str]] | None = None, timeout: float = 1800) -> tuple[bool, str]:
    """Unpacks the zip into a temporary folder, installs it (`uv sync`) and runs the tests there; the folder is
    deleted afterwards. (ok, the end of the output)."""
    steps = steps or [["uv", "sync"], ZIP_CHECK]
    tmp = Path(tempfile.mkdtemp(prefix=f"{PROJECT}_zipcheck_"))
    try:
        with zipfile.ZipFile(target) as zf:
            zf.extractall(tmp)
        (top,) = [p for p in tmp.iterdir() if p.is_dir()]
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
        out = ""
        for cmd in steps:
            res = subprocess.run(_which(cmd), cwd=top, capture_output=True, timeout=timeout, env=env, **kw)
            out = (res.stdout + res.stderr).decode("utf-8", "replace")
            if res.returncode != 0:
                return False, f"{' '.join(cmd)}: " + out[-1500:]
        return True, out[-600:]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pack(root: Path, everything: bool, name: str | None = None, extra: dict[str, Path] | None = None) -> Path:
    """psdev's own zip of its runs (used when the app cannot pack): runs not sent yet, into Downloads/pro_claude_ps."""
    runs = [r for r in _runs(root) if everything or not (r / ".packed").exists()]
    if not runs and not extra:
        raise SystemExit("psdev: nic nového k zabalení (psdev pack --all zabalí vše)")
    target = outbox() / (name or f"product_search_devlog_{datetime.now():%Y%m%d-%H%M%S}.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("summary.txt", "".join(summarize(r) + "\n" for r in runs))
        for arc, path in (extra or {}).items():
            if path.is_file():
                zf.write(path, arc)
        for r in runs:
            for f in r.iterdir():
                if f.is_file() and not f.name.startswith(".") and not f.name.endswith(".tmp"):
                    zf.write(f, f"psdev/{r.name}/{f.name}")
    for r in runs:
        (r / ".packed").touch()
    return target


def _own_code_time() -> float:
    try:
        return Path(__file__).stat().st_mtime
    except OSError:
        return 0.0


def _startup_dir() -> Path:
    """The Windows Startup folder. PSDEV_STARTUP_DIR overrides it, so tests never write to the real one."""
    override = os.environ.get("PSDEV_STARTUP_DIR")
    if override:
        return Path(override)
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _autostart_belongs_to(root: Path) -> bool:
    """Does the login script already point at this project? (Never re-point one that belongs elsewhere,
    e.g. a real install, when restart_watch runs from a test's temporary root.) Slashes and case are
    normalized: a Windows path renders with backslashes, and its drive compares case-insensitively."""
    script = _startup_dir() / f"{PROJECT}_{TOOL}_watch.vbs"

    def norm(s: object) -> str:
        return str(s).replace("\\", "/").rstrip("/").lower()

    try:
        return norm(root) in norm(script.read_text(encoding="utf-8"))
    except OSError:
        return False


def restart_watch(root: Path) -> str:
    """Stops the running watcher (it holds psdev's old code in memory, and - started as `uv run psdev watch` -
    also psdev.exe, which blocks patches that change pyproject.toml) and starts a new one as `python -m`."""
    info = _read(devlog(root) / "watch.json", {})
    pid = info.get("pid")
    if not _alive(pid):
        return "Hlídání neběží, není co restartovat (zapnout: uv run psdev watch --background)."
    if pid == os.getpid():
        return "Hlídání běží v tomto procesu."
    _kill_one(pid)  # only the watcher itself: a plan it started (maybe the one asking for this) goes on
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    if os.name == "nt":
        with contextlib.suppress(Exception):  # the login script too: never through psdev.exe again
            if _autostart_belongs_to(root):  # only ours: a test root never clobbers a real install's script
                autostart(root, True)
    proc = _spawn([sys.executable, "-m", f"{TOOL}.tool", "watch"], root, devlog(root) / "watch.log")
    return f"Hlídání restartováno s novým kódem (pid {proc.pid})."


def watch(root: Path) -> None:
    """Apply new patches as they appear in Downloads and start their plans; runs until stopped. When a patch
    changed psdev itself, the watcher starts itself again so that it never runs old code."""
    other = _read(devlog(root) / "watch.json", {}).get("pid")
    if other and other != os.getpid() and _alive(other):  # one watcher per project: two would start each plan twice
        print(f"psdev: hlídání už běží (pid {other}); druhé se nespouští.")
        return
    _write(devlog(root) / "watch.json", {"pid": os.getpid(), "since": time.time()})
    with contextlib.suppress(OSError):
        release_claimed(root, downloads())
    loaded = _own_code_time()
    while True:
        if _own_code_time() != loaded and not busy_runs(root):
            _write(devlog(root) / "watch.json", {"pid": None, "since": time.time()})  # the successor may start
            _spawn([sys.executable, "-m", f"{TOOL}.tool", "watch"], root, devlog(root) / "watch.log")
            return
        with contextlib.suppress(Exception):
            # one thing at a time on this computer: new patches wait until every running plan ends, of this
            # project and of the others (msdev, mradev... register theirs in the same place)
            if waiting_for(root) or not any(downloads().glob(PATCH_GLOB)):
                time.sleep(WATCH_EVERY_S)
                continue
            with global_turn():
                if waiting_for(root):
                    continue
                before = {p.name for p in (devlog(root) / "patches").glob("*.json")} if (
                    devlog(root) / "patches").is_dir() else set()  # fmt: skip
                done = apply(root, downloads(), limit=1)  # one patch, one plan: the next one gets its own turn
                new = [p for p in (devlog(root) / "patches").glob("*.json") if p.name not in before] if done else []
                started = [(_read(p, {}), start_plan(root, _read(p, {})))
                           for p in sorted(new, key=lambda p: _read(p, {}).get("applied", 0))][-1:]  # fmt: skip
            if done:
                for m, _run in started:
                    notify(
                        root,
                        f"{PROJECT}: {m.get('title', 'patch')}",
                        f"Patch rozbalen ({m.get('phase', '?')}), testy běží na pozadí. Ozvu se, až doběhnou.",
                    )
        time.sleep(WATCH_EVERY_S)


def autostart(root: Path, on: bool) -> str:
    """Start `psdev watch` at login (Windows: a hidden script in the Startup folder)."""
    if os.name != "nt":
        return "Automatické spouštění umím zatím jen na Windows; na Linuxu dej psdev watch do systemd --user."
    folder = _startup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{PROJECT}_{TOOL}_watch.vbs"
    if not on:
        script.unlink(missing_ok=True)
        return "Vypnuto: psdev watch se už po přihlášení nespustí."
    uv = shutil.which("uv") or "uv"
    script.write_text(f'Set sh = CreateObject("WScript.Shell")\nsh.CurrentDirectory = "{root}"\n'
                      f'sh.Run """{uv}"" run python -m {TOOL}.tool watch", 0, False\n',
                      encoding="utf-8")  # fmt: skip - python -m: no psdev.exe is held (patches may reinstall it)
    return f"Zapnuto: po přihlášení se spustí skrytě ({script})."


def main(argv: list[str] | None = None) -> None:
    try:
        _main(argv)
    except SystemExit as exc:  # its message in the tool's own name too
        if isinstance(exc.code, str):
            raise SystemExit(_t(exc.code)) from None
        raise


def queue_note(run: Path) -> str:
    """For the messages after a start: what the new run waits for, when it waits."""
    ahead = ahead_of(run)
    return f"\nČeká ve frontě (jeden běh na počítači naráz), před ním: {', '.join(ahead)}" if ahead else ""


def _main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_runner"]:
        configure(Path(argv[1]).resolve().parent.parent)  # <root>/.devlog/<run>
        _runner(Path(argv[1]))
        return
    if argv[:1] == ["_queued"]:
        configure(Path(argv[1]).resolve())
        _queued(Path(argv[1]), Path(argv[2]))
        return
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(prog=TOOL, description=_t(__doc__ or ""),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply", help="rozbalí nové patche z Downloads a spustí jejich testy na pozadí")
    a.add_argument("--from", dest="folder", type=Path, default=None)
    a.add_argument("--no-plan", action="store_true", help="jen rozbalit, nic nespouštět")
    a.add_argument("--now", action="store_true", help="nečekat ve frontě na běžící plán")
    sub.add_parser("again", help="znovu spustí testy posledního patche")
    w = sub.add_parser("watch", help="hlídá Downloads a nové patche rozbalí a otestuje samo")
    w.add_argument("--background", action="store_true", help="na pozadí, bez okna")
    w.add_argument("--restart", action="store_true", help="ukončí běžící hlídání a spustí ho znovu s novým kódem")
    au = sub.add_parser("autostart", help=_t("psdev watch po přihlášení do Windows: on / off"))
    au.add_argument("state", choices=["on", "off"])
    sub.add_parser("check", help="testy, lint, web testy a build na pozadí")
    ac = sub.add_parser("accept", help="akceptační test celé aplikace naostro na pozadí, výsledek jako zip pro Clauda")
    ac.add_argument("--quick", action="store_true", help="bez AI výběru a hledání v obchodech")
    ac.add_argument("--draft", action="store_true", help="AI znovu navrhne šablonu sestavy")
    r = sub.add_parser("run", help=_t("libovolný příkaz na pozadí: psdev run JMÉNO -- příkaz ..."))
    r.add_argument("name")
    r.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("status", help="běhy a jejich stav")
    ib = sub.add_parser("inbox", help="co čeká na odeslání Claudovi")
    ib.add_argument("--clear", action="store_true", help="vše odesláno")
    s = sub.add_parser("summary", help="krátké shrnutí běhů, které ještě nebyly hlášené")
    s.add_argument("runs", nargs="*")
    s.add_argument("--all", action="store_true", help="i už hlášené")
    t = sub.add_parser("tail", help="konec logu běhu")
    t.add_argument("run", nargs="?")
    t.add_argument("-n", type=int, default=40)
    k = sub.add_parser("stop", help="zastaví běh")
    k.add_argument("run", nargs="?")
    p = sub.add_parser("pack", help=_t("balíček logů pro Clauda do Downloads (balení projektu, nebo logy psdev)"))
    p.add_argument("--all", action="store_true")
    p.add_argument("--no-ai", action="store_true", help="bez rozboru AI modely")
    sub.add_parser("notify-test", help="vyzkouší oznámení Windows")
    sub.add_parser("clean", help="smazat cache a výstupy buildu (__pycache__, .pytest_cache, .ruff_cache, web/dist)")
    z = sub.add_parser("zip", help="celý projekt do jednoho zipu v Downloads (bez .env a soukromých dat)")
    z.add_argument("--out", help="jiná složka než Downloads\\<outbox>")
    z.add_argument("--history", action="store_true", help="přibalit celou historii gitu (git bundle)")
    z.add_argument("--check", action="store_true", help="ověřit: rozbalit do dočasné složky, uv sync, testy, smazat")
    args = ap.parse_args(argv)
    root = project_root()
    configure(root)

    if args.cmd not in ("inbox", "watch") and (waiting := inbox_lines(root, INBOX_SHOWN)):
        print("\n".join(waiting) + "\n   (vyřízeno: uv run psdev inbox --clear)\n")
    if args.cmd == "apply" and not args.no_plan and not args.now and (busy := waiting_for(root)):
        q = enqueue(root, args.folder or downloads(), busy)
        print(f"Ještě běží {', '.join(busy)}. Nové patche jsou ve frontě: rozbalí se a jejich "
              f"testy spustí samy, až to doběhne (pid {q['pid']}). Stav: uv run psdev status\n"
              "Hned (souběžně) jen s: uv run psdev apply --now")  # fmt: skip
    elif args.cmd == "apply":
        done = apply(root, args.folder or downloads())
        print("Rozbaleno: " + (", ".join(done) if done else "nic nového"))
        if done and not args.no_plan and (m := last_manifest(root)):
            print(f"\n{m.get('title')} — {m.get('phase')}\n{m.get('summary_cs', '')}")
            run = start_plan(root, m)
            print(f"\nTesty běží na pozadí (bez oken, i po zavření PowerShellu): {run.name}\n"
                  "Až doběhnou, ozve se oznámení Windows a okno se zprávou, co poslat Claudovi.")  # fmt: skip
    elif args.cmd == "again":
        m = last_manifest(root) or newest_zip_manifest(downloads())
        if not m:
            raise SystemExit("psdev: žádný patch s plánem (PSDEV_PATCH.json) zatím nebyl rozbalen")
        run = start_plan(root, m)
        print(f"Znovu: {m.get('title')} — běží na pozadí: {run.name}{queue_note(run)}")
    elif args.cmd == "watch":
        if args.restart:
            print(restart_watch(root))
        elif args.background:
            proc = _spawn([sys.executable, "-m", f"{TOOL}.tool", "watch"], root, devlog(root) / "watch.log")
            print(f"Hlídání běží na pozadí (pid {proc.pid}). Stav: uv run psdev status")
        else:
            print("Hlídám Downloads (Ctrl+C ukončí)…")
            watch(root)
    elif args.cmd == "autostart":
        print(autostart(root, args.state == "on"))
    elif args.cmd == "check":
        run = start(root, "check", check_lanes(root))
        print(f"Kontrola běží na pozadí: {run.name}{queue_note(run)}")
    elif args.cmd == "run":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            raise SystemExit("psdev run JMÉNO -- příkaz ...")
        run = start(root, args.name, [[{"id": args.name, "cmd": command}]])
        print(f"Běží na pozadí: {run.name}{queue_note(run)}\nStav: uv run psdev status · shrnutí: uv run psdev summary")
    elif args.cmd == "status":
        print("\n".join(status_lines(root)))
    elif args.cmd == "inbox":
        if args.clear:
            _write(devlog(root) / "inbox.json", [])
            print("Vyřízeno.")
        else:
            print("\n".join(inbox_lines(root)) or "Nic nečeká.")
    elif args.cmd == "summary":
        runs = [_find(root, n) for n in args.runs] if args.runs else [
            r for r in _runs(root) if args.all or not (r / ".reported").exists()]  # fmt: skip
        if not runs:
            print("Nic nového (psdev summary --all ukáže vše).")
        for run in runs:
            print(summarize(run))
            if _read(run / "meta.json", {}).get("state") not in ("running", "starting", "queued"):
                (run / ".reported").touch()
    elif args.cmd == "tail":
        run = _find(root, args.run)
        for f in sorted(run.glob("*.log"), key=lambda f: f.stat().st_mtime)[-2:]:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            print(f"== {f.name}")
            print("\n".join(ln for ln in lines[-args.n :] if not NOISE.search(ln)))
    elif args.cmd == "stop":
        run = _find(root, args.run)
        stop(run)
        print(f"Zastaveno: {run.name}")
    elif args.cmd == "pack":
        cmd = [*PACK_CMD, *(["--all"] if args.all else []), *(["--no-ai"] if args.no_ai else [])]
        if not PACK_CMD or subprocess.run(_which(cmd), cwd=root).returncode != 0:
            print("psdev: balíček aplikace se nepodařil, balím jen logy psdev")
            print(f"Zabaleno: {pack(root, args.all)}")
    elif args.cmd == "accept" and not ACCEPT_CMD:
        print("Tento projekt nemá akceptační test ([tool.psdev] accept).")
    elif args.cmd == "accept":
        run = start_plan(root, accept_manifest(args.quick, args.draft))
        print(f"Akceptační test běží na pozadí: {run.name}{queue_note(run)}\nAž doběhne, ozve se oznámení a v "
              f"Downloads\\{OUTBOX} bude pro_claude_accept_*.zip.")  # fmt: skip
    elif args.cmd == "clean":
        gone = clean(root)
        print(f"Smazáno {len(gone)} složek s cache a výstupy buildu."
              + (f" Např.: {', '.join(gone[:5])}" if gone else ""))  # fmt: skip
    elif args.cmd == "zip":
        target = zip_project(root, Path(args.out) if args.out else None, history=args.history)
        print(f"Zabaleno: {target} ({len(zip_files(root))} souborů + OBNOVA.md"
              + (" + historie gitu" if args.history else "") + f"; vynecháno .env a soukromé: {', '.join(PRIVATE)})")
        if args.check:
            print("Ověřuji: rozbaluji do dočasné složky, uv sync, testy...")
            ok, tail = check_zip(target)
            print(("Ověřeno: z rozbaleného zipu projekt jde nainstalovat a testy prošly." if ok
                   else "Ověření SELHALO:") + "\n" + tail.strip()[-600:])  # fmt: skip
            if not ok:
                raise SystemExit(1)
    elif args.cmd == "notify-test":
        notify(root, f"{PROJECT}: zkouška", "Takhle vypadá zpráva, že je něco hotové a co poslat Claudovi.")
        print("Odesláno: mělo by se ukázat oznámení vpravo dole a okno se zprávou.")
    if args.cmd in ("check", "run", "apply", "again", "accept"):
        print(f"Logy: {devlog(root)}")


if __name__ == "__main__":
    main()
