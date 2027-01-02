"""Build country maps in advance, one after another: python -m garmin_routes.tools.prebuild at pl

Run it through the machine's RAM lock (a build takes a few GB). A country whose map is ready is
skipped, so the command can be repeated.
"""

from __future__ import annotations

import sys

from app_kit.console import utf8_console

from garmin_routes.api.locks import resolve_country_region
from garmin_routes.api.settings import Settings
from garmin_routes.api.worker import execute_data_build
from garmin_routes.diagnostics import say


def main(countries: list[str]) -> int:
    utf8_console()
    settings = Settings()
    for country in countries:
        slug, region_path, approx_size = resolve_country_region(country)
        if (settings.tiles_dir / slug / "manifest.json").is_file():
            say(f"{region_path}: mapa je připravená, přeskakuji")
            continue
        say(f"{region_path}: stavím mapu ({approx_size})")
        execute_data_build(
            slug, region_path, approx_size, data_dir=settings.data_dir, tiles_dir=settings.tiles_dir
        )
        say(f"{region_path}: hotovo")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
