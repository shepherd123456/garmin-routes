"""Download settings: polite by default, robots.txt waived only for official data sources."""

from garmin_routes import net


def test_robots_are_waived_only_for_the_official_data_sources() -> None:
    config = net.make_config()
    assert set(config.robots_exempt_hosts) == {
        "download.geofabrik.de",
        "overpass-api.de",
        "overpass.private.coffee",
    }


def test_the_agent_names_the_app_and_nothing_personal() -> None:
    agent = net.make_config().user_agent
    assert agent.startswith("garmin-routes/") and "@" not in agent


def test_overpass_speaks_http1_only() -> None:
    assert net.make_config(http2=False).http2 is False
