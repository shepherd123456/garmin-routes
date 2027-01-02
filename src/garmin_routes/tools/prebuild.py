"""Build country maps in advance, one after another: python -m garmin_routes.tools.prebuild at pl

Run it through the machine's RAM lock (a build takes a few GB). A country whose map is ready is
skipped, so the command can be repeated. Exit code 1 when a country failed; the others are built.
"""

from __future__ import annotations

import sys

from app_kit.console import utf8_console

from garmin_routes.api.locks import resolve_country_region
from garmin_routes.api.settings import Settings
from garmin_routes.api.worker import execute_data_build
from garmin_routes.diagnostics import say
from garmin_routes.extract import OsmTileStore


def main(countries: list[str]) -> int:
    utf8_console()
    settings = Settings()
    store = OsmTileStore(data_dir=settings.data_dir)
    failed = False
    for country in countries:
        slug, region_path, approx_size = resolve_country_region(country)
        if store.has_cache(settings.tiles_dir / slug):
            say(f"{region_path}: mapa je připravená, přeskakuji")
            continue
        say(f"{region_path}: stavím mapu ({approx_size})")
        built = execute_data_build(
            slug, region_path, approx_size, data_dir=settings.data_dir, tiles_dir=settings.tiles_dir
        )
        failed = failed or not built
        say(f"{region_path}: hotovo" if built else f"{region_path}: stavba selhala, viz výpis výše")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
