"""Registry of generated routes: list, rename and choose a route to run."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from garmin_routes.api.route_schemas import ChooseResponse, RouteSummary, RouteUpdate
from garmin_routes.api.routers.runs import require_private
from garmin_routes.api.settings import Settings
from garmin_routes.learning.registry import (
    InvalidStatusError,
    RegisteredRoute,
    RouteNotFoundError,
    RouteRegistry,
)
from garmin_routes.learning.store import LearningStore

router = APIRouter(prefix="/api/routes", tags=["routes"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_registry(settings: Annotated[Settings, Depends(get_settings)]) -> RouteRegistry:
    return RouteRegistry(LearningStore(settings.learning_db_path))


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trasa nenalezena.")


def _summary(settings: Settings, route: RegisteredRoute) -> RouteSummary:
    gpx_available = False
    if route.gpx_filename:
        gpx_path = settings.jobs_dir / route.job_id / "gpx" / f"{route.route_id}.gpx"
        gpx_available = gpx_path.is_file()
    gpx_url = f"/api/routes/{route.route_id}.gpx" if gpx_available else None
    return RouteSummary(
        route_id=route.route_id,
        code=route.code,
        title=route.title,
        user_title=route.user_title,
        display_title=route.display_title,
        landmarks=route.landmarks,
        job_id=route.job_id,
        profile=route.profile,
        length_km=route.length_km,
        start_label=route.start_label,
        start_lat=route.start_lat,
        start_lon=route.start_lon,
        created_at=route.created_at,
        status=route.status,  # type: ignore[arg-type]
        chosen_at=route.chosen_at,
        gpx_filename=route.gpx_filename,
        gpx_url=gpx_url,
        gpx_available=gpx_available,
    )


# The registry holds the owner's starts and routes: never shown in public mode.
@router.get("", operation_id="list_routes", dependencies=[Depends(require_private)])
def list_routes(
    settings: Annotated[Settings, Depends(get_settings)],
    registry: Annotated[RouteRegistry, Depends(get_registry)],
    status_filter: Annotated[list[str] | None, Query(alias="status")] = None,
) -> list[RouteSummary]:
    registry.sync_from_jobs(settings.jobs_dir)
    try:
        routes = registry.list_routes(status_filter)
    except InvalidStatusError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Neznámý stav: {exc}"
        ) from exc
    return [_summary(settings, route) for route in routes]


@router.patch("/{route_id}", operation_id="update_route", dependencies=[Depends(require_private)])
def update_route(
    route_id: str,
    payload: RouteUpdate,
    settings: Annotated[Settings, Depends(get_settings)],
    registry: Annotated[RouteRegistry, Depends(get_registry)],
) -> RouteSummary:
    try:
        route = registry.set_user_title(route_id, payload.user_title)
    except RouteNotFoundError as exc:
        raise _not_found() from exc
    return _summary(settings, route)


@router.post(
    "/{route_id}/choose", operation_id="choose_route", dependencies=[Depends(require_private)]
)
def choose_route(
    route_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    registry: Annotated[RouteRegistry, Depends(get_registry)],
) -> ChooseResponse:
    try:
        route = registry.get_route(route_id)
    except RouteNotFoundError as exc:
        raise _not_found() from exc

    summary = _summary(settings, route)
    if not summary.gpx_available:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=(
                "Soubor této trasy už neexistuje (staré úlohy se po týdnu mažou). "
                "Vygeneruj trasu znovu."
            ),
        )

    route = registry.choose(route_id)
    summary = _summary(settings, route)
    return ChooseResponse(route=summary, gpx_url=summary.gpx_url)
