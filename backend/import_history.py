import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

from database import SessionLocal, engine
from import_runner import parse_run_data
from models import Base, Run
from producer import RunEventProducer

load_dotenv()

APP_ID = "2868840"
PROFILE = "profile1"


def find_steam_root() -> Path:
    """Locate the Steam installation directory."""
    env = os.getenv("STEAM_PATH")
    if env:
        p = Path(env)
        if (p / "userdata").is_dir():
            return p

    if os.name == "nt":
        import winreg

        for hive, subkey, value in [
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        ]:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    p = Path(winreg.QueryValueEx(key, value)[0])
                if (p / "userdata").is_dir():
                    return p
            except OSError:
                pass

    for p in [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")]:
        if (p / "userdata").is_dir():
            return p

    raise RuntimeError("Could not locate Steam. Set STEAM_PATH in .env")


def find_userdata(steam_root: Path) -> Path:
    """Pick the right userdata subfolder (numeric Steam ID)."""
    userdata = steam_root / "userdata"

    env_id = os.getenv("STEAM_USER_ID")
    if env_id and (userdata / env_id).is_dir():
        return userdata / env_id

    for child in userdata.iterdir():
        if child.is_dir() and child.name.isdigit():
            return child

    raise RuntimeError("No Steam userdata folder found.")


def get_history_path() -> Path:
    custom_dir = os.getenv("RUN_HISTORY_DIR")
    if custom_dir:
        return Path(custom_dir)
    root = find_steam_root()
    user_dir = find_userdata(root)
    return user_dir / APP_ID / "remote" / PROFILE / "saves" / "history"


def load_existing_seeds() -> set[str]:
    """Pre-populate seen seeds from existing DB rows so old runs aren't republished."""
    db = SessionLocal()
    try:
        rows = db.query(Run.seed).all()
        return {str(seed) for (seed,) in rows if seed}
    except Exception:
        return set()
    finally:
        db.close()


def scan_and_import(history_path: Path) -> int:
    imported = 0
    if not history_path.is_dir():
        return imported

    files = sorted(
        (p for p in history_path.iterdir() if p.is_file() and p.suffix.lower() == ".run"),
        key=lambda p: p.stat().st_mtime,
    )

    db = SessionLocal()
    try:
        for file_path in files:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                seed = data.get("seed")
                if not seed:
                    continue

                if db.query(Run).filter(Run.seed == seed).first():
                    continue

                parse_run_data(data, db)
                imported += 1
                print(f"Imported run seed={seed} from {file_path.name}")
            except json.JSONDecodeError:
                # File may still be mid-write when a run finishes; retry on next poll
                db.rollback()
            except Exception as exc:
                db.rollback()
                print(f"Error importing {file_path.name}: {exc}")
    finally:
        db.close()

    return imported


async def publish_new_runs_to_kafka(history_path: Path, seen_seeds: set[str]) -> int:
    """Scan .run files and publish unseen run payloads to Kafka."""
    if not history_path.is_dir():
        return 0

    files = sorted(
        (p for p in history_path.iterdir() if p.is_file() and p.suffix.lower() == ".run"),
        key=lambda p: p.stat().st_mtime,
    )

    published = 0
    producer = RunEventProducer()
    await producer.start()
    try:
        for file_path in files:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                seed = data.get("seed")
                if not seed:
                    continue

                seed_str = str(seed)
                if seed_str in seen_seeds:
                    continue

                await producer.publish_run(seed=seed_str, run_data=data)
                seen_seeds.add(seed_str)
                published += 1
                print(f"Published run seed={seed_str} from {file_path.name}")
            except json.JSONDecodeError:
                # File may still be mid-write; retry on next scan
                continue
            except Exception as exc:
                print(f"Error publishing {file_path.name}: {exc}")
    finally:
        await producer.stop()

    return published


def main() -> None:
    parser = argparse.ArgumentParser(description="Import or publish Slay the Spire .run files")
    parser.add_argument("--watch", action="store_true", help="Continuously watch for new .run files")
    parser.add_argument("--interval", type=float, default=3.0, help="Poll interval in seconds")
    parser.add_argument(
        "--kafka",
        action="store_true",
        help="Publish new .run files to Kafka instead of writing directly to DB",
    )
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    history_path = get_history_path()

    if args.kafka:
        seen_seeds = load_existing_seeds()
        if not args.watch:
            asyncio.run(publish_new_runs_to_kafka(history_path, seen_seeds))
            return

        print(f"Watching {history_path} (Kafka mode) every {args.interval}s...")
        while True:
            asyncio.run(publish_new_runs_to_kafka(history_path, seen_seeds))
            time.sleep(args.interval)
        return

    if not args.watch:
        scan_and_import(history_path)
        return

    print(f"Watching {history_path} (Direct DB mode) every {args.interval}s...")
    while True:
        scan_and_import(history_path)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()