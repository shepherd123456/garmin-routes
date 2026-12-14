"""Pydantic schemas for the AI review and the AI gate status."""

from __future__ import annotations

from pydantic import BaseModel, Field

from garmin_routes.ai.gate import Spending


class SpendingOut(BaseModel):
    calls: int = 0
    paid_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0

    @classmethod
    def from_spending(cls, spending: Spending) -> SpendingOut:
        return cls(
            calls=spending.calls,
            paid_calls=spending.paid_calls,
            tokens_in=spending.tokens_in,
            tokens_out=spending.tokens_out,
            cost_usd=spending.cost_usd,
        )


class AiStatusOut(BaseModel):
    # An AI gate address is set and public mode is off.
    configured: bool
    # The gate answered its health check just now.
    reachable: bool = False
    models_available: int = 0
    allow_paid: bool = False
    today: SpendingOut = Field(default_factory=SpendingOut)
    week: SpendingOut = Field(default_factory=SpendingOut)
    paid_month_left_usd: float | None = None


class ReviewRequest(BaseModel):
    # Ask again even when the loops did not change: only the gate's strongest models this time.
    fresh: bool = False


class RouteVerdictOut(BaseModel):
    route_id: str
    # The average of the opinions (one decimal); each opinion's own score is in `scores`.
    score: float = Field(..., ge=1, le=10)
    scores: list[int] = []
    verdict: str
    pros: list[str] = []
    cons: list[str] = []


class OpinionOut(BaseModel):
    model: str
    provider: str
    best_route_id: str


class RouteReviewOut(BaseModel):
    job_id: str
    summary: str
    best_route_id: str
    routes: list[RouteVerdictOut]
    # The model whose words are shown (the first opinion).
    model: str
    provider: str
    opinions: list[OpinionOut] = []
    # All opinions picked the same best loop.
    agree: bool = True
    # "best" when only the gate's strongest models answered ("A more thorough opinion").
    quality: str = "any"
    created_at: str
    cached: bool = False
