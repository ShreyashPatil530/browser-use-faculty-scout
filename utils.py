"""
Utility functions: logging, progress I/O, CSV/JSON export, delays, robots.txt.
"""
import asyncio
import json
import logging
import random
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd

from config import (
    DELAY_MIN,
    DELAY_MAX,
    LOGS_DIR,
    OUTPUT_DIR,
    PROGRESS_FILE,
    SCREENSHOTS_DIR,
)
from models import FacultyData


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def setup_logging() -> logging.Logger:
    """Configure root logger with console + rotating file output."""
    LOGS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    fmt = "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(),
        logging.FileHandler(LOGS_DIR / f"scout_{timestamp}.log", encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)
    return logging.getLogger("faculty_scout")


logger = setup_logging()


# ---------------------------------------------------------------------------
# Progress persistence
# ---------------------------------------------------------------------------

def load_progress() -> dict:
    """Load progress.json; return an empty scaffold if missing or corrupt."""
    if Path(PROGRESS_FILE).exists():
        try:
            with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Ensure required keys exist
            data.setdefault("completed_universities", [])
            data.setdefault("data", [])
            return data
        except (json.JSONDecodeError, IOError) as exc:
            logger.warning(f"Could not load progress file ({exc}). Starting fresh.")
    return {"completed_universities": [], "data": []}


def save_progress(progress: dict) -> None:
    """Atomically write progress to disk via a temp file + rename."""
    tmp = Path(str(PROGRESS_FILE) + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(progress, f, indent=2, default=_json_default)
        tmp.replace(PROGRESS_FILE)
        n_done = len(progress.get("completed_universities", []))
        n_data = len(progress.get("data", []))
        logger.info(f"Progress saved — {n_done} universities done, {n_data} records.")
    except IOError as exc:
        logger.error(f"Failed to save progress: {exc}")
        tmp.unlink(missing_ok=True)


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Not serializable: {type(obj)}")


# ---------------------------------------------------------------------------
# Data serialisation helpers
# ---------------------------------------------------------------------------

def faculty_to_dict(f: FacultyData) -> dict:
    """Serialise FacultyData to a plain dict (research_areas stays a list)."""
    return f.model_dump()


def dict_to_faculty(d: dict) -> FacultyData | None:
    """Deserialise a dict back to FacultyData; return None on validation error."""
    try:
        return FacultyData(**d)
    except Exception as exc:
        logger.warning(f"Skipping bad record ({exc}): {d}")
        return None


# ---------------------------------------------------------------------------
# Output export
# ---------------------------------------------------------------------------

def save_output(data: list[FacultyData]) -> None:
    """Write faculty data to output/faculty_data.csv and output/faculty_data.json."""
    OUTPUT_DIR.mkdir(exist_ok=True)

    if not data:
        logger.warning("save_output called with empty data — nothing written.")
        return

    # Build DataFrame
    rows = [
        {
            "name": f.name,
            "email": f.email,
            "title": f.title,
            "department": f.department,
            "research_areas": "|".join(f.research_areas),  # pipe-delimited in CSV
            "university": f.university,
            "profile_url": f.profile_url,
        }
        for f in data
    ]
    columns = ["name", "email", "title", "department", "research_areas", "university", "profile_url"]
    df = pd.DataFrame(rows, columns=columns)

    csv_path = OUTPUT_DIR / "faculty_data.csv"
    df.to_csv(csv_path, index=False, encoding="utf-8")
    logger.info(f"CSV  → {csv_path}  ({len(df)} rows)")

    json_path = OUTPUT_DIR / "faculty_data.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([faculty_to_dict(item) for item in data], f, indent=2, ensure_ascii=False)
    logger.info(f"JSON → {json_path}  ({len(data)} records)")


# ---------------------------------------------------------------------------
# Human-like delay
# ---------------------------------------------------------------------------

async def random_delay() -> None:
    """Async sleep for a random duration to mimic human browsing pace."""
    seconds = random.uniform(DELAY_MIN, DELAY_MAX)
    logger.debug(f"Waiting {seconds:.1f}s …")
    await asyncio.sleep(seconds)


# ---------------------------------------------------------------------------
# Robots.txt
# ---------------------------------------------------------------------------

def check_robots_txt(url: str) -> bool:
    """
    Return True when '*' user-agent is allowed to fetch url per robots.txt.
    Falls back to True (allow) on any network or parse error.
    """
    try:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)
        rp.read()
        allowed = rp.can_fetch("*", url)
        if not allowed:
            logger.warning(f"robots.txt disallows scraping of {url}")
        return allowed
    except Exception as exc:
        logger.warning(f"robots.txt check failed for {url} ({exc}). Proceeding anyway.")
        return True


# ---------------------------------------------------------------------------
# Directory bootstrap
# ---------------------------------------------------------------------------

def ensure_dirs() -> None:
    """Create all runtime directories if they don't already exist."""
    for d in (OUTPUT_DIR, SCREENSHOTS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)
