from datetime import datetime
import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from database import SessionLocal
from models import CardPick, RelicPick, Run
from rate_limit import rate_limit

router = APIRouter(
    prefix="/stats",
    tags=["stats"],
    dependencies=[Depends(rate_limit(limit=30, window=60, scope="stats"))],
)

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def load_ignore_lists() -> tuple[list[str], list[str]]:
    config_path = Path(os.getenv("CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    if not config_path.is_file():
        return [], []
    with open(config_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("IGNORE_CARDS", []), data.get("IGNORE_RELICS", [])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class StatsFilters:
    def __init__(
        self,
        character: str | None = Query(default=None),
        ascension: int | None = Query(default=None, ge=0),
        game_mode: str | None = Query(default=None),
        exclude_abandoned: bool = Query(default=False),
        start_after: datetime | None = Query(default=None),
        start_before: datetime | None = Query(default=None),
    ):
        self.character = character
        self.ascension = ascension
        self.game_mode = game_mode
        self.exclude_abandoned = exclude_abandoned
        self.start_after = start_after
        self.start_before = start_before

    def run_conditions(self) -> list:
        conds = []
        if self.character:
            conds.append(Run.character == self.character)
        if self.ascension is not None:
            conds.append(Run.ascension == self.ascension)
        if self.game_mode:
            conds.append(Run.game_mode == self.game_mode)
        if self.exclude_abandoned:
            conds.append(Run.was_abandoned.is_(False))
        if self.start_after:
            conds.append(Run.start_time >= self.start_after)
        if self.start_before:
            conds.append(Run.start_time <= self.start_before)
        return conds


@router.get("/overview", summary="Dashboard KPI Overview")
def stats_overview(
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    wins_expr = func.sum(case((Run.victory.is_(True), 1), else_=0))
    abandoned_expr = func.sum(case((Run.was_abandoned.is_(True), 1), else_=0))
    completed_losses_expr = func.sum(
        case((and_(Run.victory.is_(False), Run.was_abandoned.is_(False)), 1), else_=0)
    )

    row = (
        db.query(
            func.count(Run.id).label("total_runs"),
            wins_expr.label("wins"),
            abandoned_expr.label("abandoned_count"),
            completed_losses_expr.label("completed_losses"),
            func.avg(Run.floor_reached).label("avg_floor_reached"),
            func.avg(Run.run_time).label("avg_run_time_sec"),
        )
        .filter(*filters.run_conditions())
        .one()
    )

    total = row.total_runs or 0
    wins = int(row.wins or 0)
    return {
        "total_runs": total,
        "wins": wins,
        "win_rate": (wins / total) if total > 0 else 0.0,
        "abandoned_count": int(row.abandoned_count or 0),
        "completed_losses": int(row.completed_losses or 0),
        "avg_floor_reached": float(row.avg_floor_reached or 0.0),
        "avg_run_time_sec": float(row.avg_run_time_sec or 0.0),
    }


@router.get("/characterWinrate", summary="Winrate By Character")
def winrate_by_character(
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    wins_expr = func.sum(case((Run.victory.is_(True), 1), else_=0))
    total_expr = func.count(Run.id)

    rows = (
        db.query(
            Run.character,
            total_expr.label("total_runs"),
            wins_expr.label("wins"),
        )
        .filter(*filters.run_conditions())
        .group_by(Run.character)
        .order_by(total_expr.desc())
        .all()
    )

    return [
        {
            "character": r.character,
            "total_runs": r.total_runs,
            "wins": int(r.wins or 0),
            "win_rate": (int(r.wins or 0) / r.total_runs) if r.total_runs else 0.0,
        }
        for r in rows
    ]


@router.get("/ascension", summary="Stats By Ascension")
def stats_by_ascension(
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    wins_expr = func.sum(case((Run.victory.is_(True), 1), else_=0))
    abandoned_expr = func.sum(case((Run.was_abandoned.is_(True), 1), else_=0))

    rows = (
        db.query(
            Run.ascension,
            func.count(Run.id).label("total_runs"),
            wins_expr.label("wins"),
            abandoned_expr.label("abandoned_count"),
            func.avg(Run.floor_reached).label("avg_floor_reached"),
        )
        .filter(*filters.run_conditions())
        .group_by(Run.ascension)
        .order_by(Run.ascension.asc())
        .all()
    )

    return [
        {
            "ascension": r.ascension,
            "total_runs": r.total_runs,
            "wins": int(r.wins or 0),
            "abandoned_count": int(r.abandoned_count or 0),
            "win_rate": (int(r.wins or 0) / r.total_runs) if r.total_runs else 0.0,
            "avg_floor_reached": float(r.avg_floor_reached or 0.0),
        }
        for r in rows
    ]


@router.get("/trends", summary="Winrate & Run Volume Over Time")
def stats_trends(
    bucket: str = Query(default="day", pattern="^(day|week)$"),
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    # SQLite-friendly date bucketing; swap strftime for date_trunc on Postgres if needed
    fmt = "%Y-%m-%d" if bucket == "day" else "%Y-W%W"
    period_expr = func.strftime(fmt, Run.start_time).label("period")
    wins_expr = func.sum(case((Run.victory.is_(True), 1), else_=0))

    rows = (
        db.query(
            period_expr,
            func.count(Run.id).label("total_runs"),
            wins_expr.label("wins"),
        )
        .filter(Run.start_time.isnot(None), *filters.run_conditions())
        .group_by(period_expr)
        .order_by(period_expr.asc())
        .all()
    )

    return [
        {
            "period": r.period,
            "total_runs": r.total_runs,
            "wins": int(r.wins or 0),
            "win_rate": (int(r.wins or 0) / r.total_runs) if r.total_runs else 0.0,
        }
        for r in rows
    ]


@router.get("/cardOffers", summary="Card Offer, Pick Rate & Win Rate")
def card_offers(
    limit: int = Query(default=50, ge=1, le=200),
    min_offers: int = Query(default=5, ge=0),
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    ignore_cards, _ = load_ignore_lists()
    offered_expr = func.count(CardPick.id)
    picked_expr = func.sum(case((CardPick.was_picked.is_(True), 1), else_=0))
    picked_wins_expr = func.sum(
        case((and_(CardPick.was_picked.is_(True), Run.victory.is_(True)), 1), else_=0)
    )
    upgraded_picks_expr = func.sum(
        case((and_(CardPick.was_picked.is_(True), CardPick.upgrade_level > 0), 1), else_=0)
    )

    rows = (
        db.query(
            CardPick.card_id,
            offered_expr.label("offered_count"),
            picked_expr.label("picked_count"),
            picked_wins_expr.label("picked_wins"),
            upgraded_picks_expr.label("upgraded_picks"),
        )
        .join(Run, Run.id == CardPick.run_id)
        .filter(CardPick.card_id.not_in(ignore_cards), *filters.run_conditions())
        .group_by(CardPick.card_id)
        .having(offered_expr >= min_offers)
        .order_by(picked_expr.desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "card_id": r.card_id,
            "offered_count": r.offered_count,
            "picked_count": int(r.picked_count or 0),
            "pick_rate": (int(r.picked_count or 0) / r.offered_count) if r.offered_count else 0.0,
            "win_rate_when_picked": (
                (int(r.picked_wins or 0) / int(r.picked_count))
                if int(r.picked_count or 0) > 0
                else 0.0
            ),
            "upgraded_picks": int(r.upgraded_picks or 0),
        }
        for r in rows
    ]


@router.get("/relicTiming", summary="Relic Acquisition Floor & Win Rate")
def relic_timing(
    limit: int = Query(default=50, ge=1, le=200),
    min_picks: int = Query(default=3, ge=0),
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    _, ignore_relics = load_ignore_lists()
    picks_expr = func.count(RelicPick.id)
    wins_expr = func.sum(case((Run.victory.is_(True), 1), else_=0))

    rows = (
        db.query(
            RelicPick.relic_id,
            picks_expr.label("times_picked"),
            wins_expr.label("wins"),
            func.avg(RelicPick.floor_added).label("avg_floor_added"),
        )
        .join(Run, Run.id == RelicPick.run_id)
        .filter(RelicPick.relic_id.not_in(ignore_relics), *filters.run_conditions())
        .group_by(RelicPick.relic_id)
        .having(picks_expr >= min_picks)
        .order_by(picks_expr.desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "relic_id": r.relic_id,
            "times_picked": r.times_picked,
            "wins": int(r.wins or 0),
            "win_rate": (int(r.wins or 0) / r.times_picked) if r.times_picked else 0.0,
            "avg_floor_added": float(r.avg_floor_added or 0.0),
        }
        for r in rows
    ]


@router.get("/deathCauses", summary="Top Defeat Encounters")
def death_causes(
    limit: int = Query(default=20, ge=1, le=100),
    filters: StatsFilters = Depends(),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(
            Run.killed_by_encounter,
            func.count(Run.id).label("deaths"),
            func.avg(Run.floor_reached).label("avg_floor_reached"),
        )
        .filter(
            Run.victory.is_(False),
            Run.killed_by_encounter.isnot(None),
            *filters.run_conditions(),
        )
        .group_by(Run.killed_by_encounter)
        .order_by(func.count(Run.id).desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "encounter": r.killed_by_encounter,
            "deaths": r.deaths,
            "avg_floor_reached": float(r.avg_floor_reached or 0.0),
        }
        for r in rows
    ]