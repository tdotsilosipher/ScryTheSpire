from sqlalchemy import Column, Integer, String, Boolean, DateTime, JSON, ForeignKey
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True, index=True)
    character = Column(String, index=True)
    ascension = Column(Integer, index=True)
    victory = Column(Boolean, index=True)
    floor_reached = Column(Integer)
    seed = Column(String, index=True)
    run_time = Column(Integer)
    start_time = Column(DateTime, index=True)
    platform = Column(String)
    build_id = Column(String)
    game_mode = Column(String, index=True)
    was_abandoned = Column(Boolean, index=True)
    killed_by_encounter = Column(String, nullable=True, index=True)
    killed_by_event = Column(String, nullable=True)
    full_history = Column(JSON, nullable=True)

    cards = relationship("CardPick", back_populates="run", cascade="all, delete-orphan")
    relics = relationship("RelicPick", back_populates="run", cascade="all, delete-orphan")


class CardPick(Base):
    __tablename__ = "card_picks"

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("runs.id"), index=True)
    card_id = Column(String, index=True)
    floor_added = Column(Integer)
    upgrade_level = Column(Integer, default=0)
    enchantment = Column(JSON, nullable=True)
    was_picked = Column(Boolean, default=True, index=True)
    run = relationship("Run", back_populates="cards")


class RelicPick(Base):
    __tablename__ = "relic_picks"

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("runs.id"), index=True)
    relic_id = Column(String, index=True)
    floor_added = Column(Integer)
    props = Column(JSON, nullable=True)
    run = relationship("Run", back_populates="relics")