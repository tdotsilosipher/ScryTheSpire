import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import SessionLocal
from models import CardPick, RelicPick, Run
from rate_limit import rate_limit

router = APIRouter(
    prefix="/stats",
    tags=["stats"],
    # 30 requests/minute GLOBALLY across all /stats/* endpoints.
    dependencies=[Depends(rate_limit(limit=30, window=60, scope="stats"))],
)

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def load_ignore_lists() -> tuple[list[str], list[str]]:
    """Read IGNORE_CARDS and IGNORE_RELICS from config.json."""
    config_path = Path(os.getenv("CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    if not config_path.is_file():
        return [], []

    with open(config_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    ignore_cards = data.get("IGNORE_CARDS", [])
    ignore_relics = data.get("IGNORE_RELICS", [])
    return ignore_cards, ignore_relics


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Character Stats
@router.get(
    "/characterWinrate",
    summary="Winrate By Character",
    description="Returns win rate, total run count, and total win for each character.",
)
def winrate_by_character(db: Session = Depends(get_db)):
    chars = db.query(Run.character).distinct().all()
    result = []
    for (char,) in chars:
        total = db.query(Run).filter(Run.character == char).count()
        wins = db.query(Run).filter(Run.character == char, Run.victory == True).count()
        result.append({
            "character": char,
            "total_runs": total,
            "wins": wins,
            "win_rate": wins / total if total > 0 else 0,
        })
    return result


# Cards
@router.get(
    "/topCards",
    summary="Most Picked Cards",
    description="Returns most picked cards sorted by descending pick count, starter cards are excluded.",
)
def top_cards(limit: int = 100, db: Session = Depends(get_db)):
    ignore_cards, _ = load_ignore_lists()
    picks = (
        db.query(CardPick.card_id, func.count(CardPick.id).label("pick_count"))
        .filter(
            CardPick.was_picked == True,
            CardPick.card_id.not_in(ignore_cards),
        )
        .group_by(CardPick.card_id)
        .order_by(func.count(CardPick.id).desc())
        .limit(limit)
        .all()
    )
    return [{"card_id": c, "count": cnt} for c, cnt in picks]


@router.get(
    "/cardWinrate",
    summary="Highest Winrate Cards.",
    description="Returns highest win rate cards, with minimum pick count, starter cards are excluded.",
)
def card_winrate(limit: int = 100, minPicks: int = 0, db: Session = Depends(get_db)):
    ignore_cards, _ = load_ignore_lists()
    results = (
        db.query(
            CardPick.card_id,
            func.count(CardPick.id).label("pick_count"),
            func.sum(Run.victory).label("win_count"),
        )
        .join(Run, Run.id == CardPick.run_id)
        .filter(
            CardPick.was_picked == True,
            CardPick.card_id.not_in(ignore_cards),
        )
        .group_by(CardPick.card_id)
        .having(func.count(CardPick.id) >= minPicks)
        .all()
    )

    sorted_results = sorted(
        results,
        key=lambda x: (x.win_count / x.pick_count) if x.pick_count > 0 else 0,
        reverse=True,
    )[:limit]

    return [
        {
            "card_id": r.card_id,
            "times_picked": r.pick_count,
            "wins": r.win_count,
            "win_rate": r.win_count / r.pick_count if r.pick_count > 0 else 0,
        }
        for r in sorted_results
    ]


# Relics
@router.get(
    "/topRelics",
    summary="Most Picked Relics.",
    description="Returns most picked relics sorted by descending pick count, starter relics are excluded.",
)
def top_relics(limit: int = 100, db: Session = Depends(get_db)):
    _, ignore_relics = load_ignore_lists()
    picks = (
        db.query(RelicPick.relic_id, func.count(RelicPick.id).label("pick_count"))
        .filter(RelicPick.relic_id.not_in(ignore_relics))
        .group_by(RelicPick.relic_id)
        .order_by(func.count(RelicPick.id).desc())
        .limit(limit)
        .all()
    )
    return [{"relic_id": r, "count": cnt} for r, cnt in picks]


@router.get(
    "/relicWinrate",
    summary="Highest Winrate Relics.",
    description="Returns highest win rate relics, with minimum pick count, starter relics are excluded.",
)
def relic_winrate(limit: int = 100, minPicks: int = 0, db: Session = Depends(get_db)):
    _, ignore_relics = load_ignore_lists()
    results = (
        db.query(
            RelicPick.relic_id,
            func.count(RelicPick.id).label("pick_count"),
            func.sum(Run.victory).label("win_count"),
        )
        .join(Run, Run.id == RelicPick.run_id)
        .filter(RelicPick.relic_id.not_in(ignore_relics))
        .group_by(RelicPick.relic_id)
        .having(func.count(RelicPick.id) >= minPicks)
        .all()
    )

    sorted_results = sorted(
        results,
        key=lambda x: (x.win_count / x.pick_count) if x.pick_count > 0 else 0,
        reverse=True,
    )[:limit]

    return [
        {
            "relic_id": r.relic_id,
            "times_picked": r.pick_count,
            "wins": r.win_count,
            "win_rate": r.win_count / r.pick_count if r.pick_count > 0 else 0,
        }
        for r in sorted_results
    ]