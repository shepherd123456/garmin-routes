"""Local HTTP server CLI for viewing generated loop maps in a browser."""
from __future__ import annotations

import functools
import http.server
import logging
import sys
import threading
import time
import webbrowser
from pathlib import Path

import click

logger = logging.getLogger(__name__)


class _QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    """Static file handler that routes request logs to debug logging."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        logger.debug(format, *args)


class _ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LocalMapServer:
    """Serves a generated map directory over HTTP on 127.0.0.1 in a background thread."""

    def __init__(
        self,
        directory: Path | str,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self._directory = Path(directory).resolve()
        self._host = host
        self._port = int(port)
        self._server: _ReusableThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url: str = ""

    def start(self) -> str:
        """Start the background HTTP server and return the index.html URL."""
        handler = functools.partial(
            _QuietHTTPRequestHandler,
            directory=str(self._directory),
        )
        self._server = _ReusableThreadingHTTPServer((self._host, self._port), handler)
        actual_port = int(self._server.server_address[1])
        self.url = f"http://{self._host}:{actual_port}/index.html"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="garmin-loops-http",
            daemon=True,
        )
        self._thread.start()
        return self.url

    def is_alive(self) -> bool:
        """Return True while the background server thread is running."""
        return self._thread is not None and self._thread.is_alive()

    def stop(self) -> None:
        """Shut down the HTTP server and wait for the background thread."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> LocalMapServer:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


@click.command(help="Serve a generated loops output directory over HTTP and open it in a browser.")
@click.option(
    "--dir",
    "-d",
    "out_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("routes"),
    show_default=True,
    help="Output directory containing index.html.",
)
@click.option(
    "--port",
    "-p",
    type=int,
    default=0,
    show_default=True,
    help="Port to bind on 127.0.0.1 (0 picks a free port automatically).",
)
@click.option("-v", "--verbose", is_flag=True)
def main(out_dir: Path, port: int, verbose: bool) -> None:
    """Serve the generated Folium map over http://127.0.0.1 and open it in the browser."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
    )

    directory = out_dir.resolve()
    index_path = directory / "index.html"
    if not directory.is_dir() or not index_path.is_file():
        click.echo(
            f"Map file not found: {index_path}. Generate loops first with garmin-loops.",
            err=True,
        )
        sys.exit(1)

    server = LocalMapServer(directory, port=port)
    url = server.start()
    click.echo(f"Serving {directory} at {url}")
    click.echo("Press Ctrl+C to stop.")
    webbrowser.open(url)

    try:
        while server.is_alive():
            time.sleep(0.25)
    except KeyboardInterrupt:
        click.echo("\nStopping server...")
    finally:
        server.stop()


def run() -> None:
    """Console entry point: UTF-8 output first, then the click command."""
    from garmin_routes.diagnostics import utf8_console

    utf8_console()
    main()
