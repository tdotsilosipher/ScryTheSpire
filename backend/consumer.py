import asyncio
import json
import os
import signal

from aiokafka import AIOKafkaConsumer

from database import SessionLocal, engine
from import_runner import parse_run_data
from models import Base, Run

DEFAULT_BOOTSTRAP = "localhost:9092"
DEFAULT_TOPIC = "spire.runs.logged"
DEFAULT_GROUP_ID = "scry-spire-workers"


def _persist_run_if_new(run_data: dict) -> bool:
    """Idempotently save a run payload to the database. Returns True if inserted."""
    seed = str(run_data.get("seed", "")).strip()
    if not seed:
        return False

    db = SessionLocal()
    try:
        existing = db.query(Run).filter(Run.seed == seed).first()
        if existing is not None:
            return False

        parse_run_data(run_data, db)
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def consume_runs() -> None:
    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", DEFAULT_BOOTSTRAP)
    topic = os.getenv("RUN_TOPIC", DEFAULT_TOPIC)
    group_id = os.getenv("KAFKA_CONSUMER_GROUP", DEFAULT_GROUP_ID)

    Base.metadata.create_all(bind=engine)

    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap_servers,
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            # Windows event loops may not support add_signal_handler for all signals
            pass

    await consumer.start()
    print(f"Consuming from topic='{topic}' group='{group_id}' ({bootstrap_servers})...")
    try:
        while not stop_event.is_set():
            msg_batch = await consumer.getmany(timeout_ms=1000, max_records=20)
            for _tp, messages in msg_batch.items():
                for msg in messages:
                    payload = msg.value or {}
                    run_data = payload.get("run_data", payload)
                    try:
                        inserted = await asyncio.to_thread(_persist_run_if_new, run_data)
                        if inserted:
                            print(f"Saved run seed={run_data.get('seed')} (offset={msg.offset})")
                    except Exception as exc:
                        print(f"Failed processing message at offset={msg.offset}: {exc}")
                if messages:
                    await consumer.commit()
    finally:
        await consumer.stop()


if __name__ == "__main__":
    try:
        asyncio.run(consume_runs())
    except KeyboardInterrupt:
        pass