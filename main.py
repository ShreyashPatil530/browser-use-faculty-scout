"""
University Faculty Research Scout — Entry Point

Usage:
    python main.py

Environment variables (set in .env):
    LLM_PROVIDER        groq | anthropic | openai  (default: groq)
    GROQ_API_KEY        required when LLM_PROVIDER=groq
    ANTHROPIC_API_KEY   required when LLM_PROVIDER=anthropic
    OPENAI_API_KEY      required when LLM_PROVIDER=openai
    MAX_PARALLEL        max concurrent browser sessions (default: 2)
"""

import asyncio
import io
import os
import sys
from typing import Any

from dotenv import load_dotenv

# Load .env first so PYTHONIOENCODING and other vars are available
load_dotenv()

# Fix Windows cp1252 console — browser-use uses emoji in its own log messages
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf-8-sig"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from config import (
    ANTHROPIC_MODEL,
    GROQ_MODEL,
    LLM_PROVIDER,
    MAX_PARALLEL,
    OPENAI_MODEL,
    OPENROUTER_MODEL,
    OUTPUT_DIR,
    UNIVERSITIES,
)
from extractor import FacultyExtractor
from models import FacultyData
from utils import (
    dict_to_faculty,
    ensure_dirs,
    faculty_to_dict,
    check_robots_txt,
    load_progress,
    logger,
    save_output,
    save_progress,
)
from validator import deduplicate


# ---------------------------------------------------------------------------
# LLM factory
# ---------------------------------------------------------------------------

def build_llm():
    """Instantiate the configured LLM. Raises ValueError on bad config."""
    provider = LLM_PROVIDER

    if provider == "groq":
        api_key = os.getenv("GROQ_API_KEY", "")
        if not api_key:
            raise ValueError(
                "GROQ_API_KEY is not set. "
                "Add it to your .env file or set the environment variable."
            )
        from browser_use import ChatGroq  # built into browser-use, no extra package needed

        return ChatGroq(
            model=GROQ_MODEL,
            api_key=api_key,
            temperature=0.0,
        )

    if provider == "anthropic":
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. "
                "Add it to your .env file or set the environment variable."
            )
        from browser_use import ChatAnthropic  # built into browser-use

        return ChatAnthropic(
            model=ANTHROPIC_MODEL,
            api_key=api_key,
            temperature=0.0,
            max_tokens=4096,
        )

    if provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise ValueError(
                "OPENAI_API_KEY is not set. "
                "Add it to your .env file or set the environment variable."
            )
        from browser_use import ChatOpenAI  # built into browser-use

        return ChatOpenAI(
            model=OPENAI_MODEL,
            api_key=api_key,
            temperature=0.0,
        )

    if provider == "openrouter":
        api_key = os.getenv("OPENROUTER_API_KEY", "")
        if not api_key:
            raise ValueError(
                "OPENROUTER_API_KEY is not set. "
                "Add it to your .env file or set the environment variable."
            )
        from browser_use import ChatOpenAI  # OpenRouter is OpenAI-compatible

        return ChatOpenAI(
            model=OPENROUTER_MODEL,
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=0.0,
        )

    raise ValueError(
        f"Unknown LLM_PROVIDER '{provider}'. "
        "Set LLM_PROVIDER to 'groq', 'anthropic', 'openai', or 'openrouter' in .env."
    )


# ---------------------------------------------------------------------------
# Per-university processor
# ---------------------------------------------------------------------------

async def process_university(
    university: dict,
    llm: Any,
    progress: dict,
) -> list[FacultyData]:
    """
    Scrape one university.
    Checks robots.txt, runs FacultyExtractor, and returns extracted records.
    """
    name = university["name"]
    url = university["url"]

    logger.info("")
    logger.info("=" * 64)
    logger.info(f"  Processing: {name}")
    logger.info(f"  URL:        {url}")
    logger.info("=" * 64)

    if not check_robots_txt(url):
        logger.warning(f"Skipping {name} — robots.txt disallows scraping.")
        return []

    extractor = FacultyExtractor(university=university, llm=llm)
    return await extractor.extract()


# ---------------------------------------------------------------------------
# Parallel runner (bonus: max 2 concurrent sessions)
# ---------------------------------------------------------------------------

async def run_parallel(
    universities: list[dict],
    llm: Any,
    progress: dict,
) -> None:
    """Process universities with a concurrency limit of MAX_PARALLEL."""
    sem = asyncio.Semaphore(MAX_PARALLEL)

    async def bounded(uni: dict) -> tuple[str, list[FacultyData]]:
        async with sem:
            data = await process_university(uni, llm, progress)
            return uni["name"], data

    tasks = [asyncio.create_task(bounded(u)) for u in universities]
    results: list[tuple[str, list[FacultyData]] | BaseException] = await asyncio.gather(
        *tasks, return_exceptions=True
    )

    for result in results:
        if isinstance(result, BaseException):
            logger.error(f"A parallel task raised an exception: {result}")
            continue
        uni_name, data = result
        _merge_and_persist(uni_name, data, progress)


# ---------------------------------------------------------------------------
# Sequential runner (fallback / single-session mode)
# ---------------------------------------------------------------------------

async def run_sequential(
    universities: list[dict],
    llm: Any,
    progress: dict,
) -> None:
    """Process universities one at a time."""
    for uni in universities:
        data = await process_university(uni, llm, progress)
        _merge_and_persist(uni["name"], data, progress)


# ---------------------------------------------------------------------------
# Shared merge + persist helper
# ---------------------------------------------------------------------------

def _merge_and_persist(uni_name: str, new_records: list[FacultyData], progress: dict) -> None:
    """
    Merge new_records into progress['data'], deduplicate, persist to disk.
    Marks the university as completed regardless of record count (avoids infinite retries).
    """
    existing_keys: set[tuple[str, str]] = {
        (d["name"].lower(), d["university"].lower())
        for d in progress.get("data", [])
    }

    added = 0
    for record in new_records:
        key = (record.name.lower(), record.university.lower())
        if key not in existing_keys:
            progress["data"].append(faculty_to_dict(record))
            existing_keys.add(key)
            added += 1

    if uni_name not in progress["completed_universities"]:
        progress["completed_universities"].append(uni_name)

    logger.info(f"[{uni_name}] +{added} new records  (total in progress: {len(progress['data'])})")
    save_progress(progress)

    # Re-export output files after every university so partial results are available
    all_data = _reconstruct_faculty_list(progress)
    save_output(all_data)


def _reconstruct_faculty_list(progress: dict) -> list[FacultyData]:
    """Reconstruct and deduplicate the full FacultyData list from progress dict."""
    records = [dict_to_faculty(d) for d in progress.get("data", [])]
    valid = [r for r in records if r is not None]
    return deduplicate(valid)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def main() -> None:
    ensure_dirs()

    logger.info("")
    logger.info("╔══════════════════════════════════════════════════╗")
    logger.info("║     University Faculty Research Scout            ║")
    logger.info("╚══════════════════════════════════════════════════╝")
    logger.info("")

    # Build LLM
    try:
        llm = build_llm()
        _model_name = {"groq": GROQ_MODEL, "anthropic": ANTHROPIC_MODEL, "openai": OPENAI_MODEL, "openrouter": OPENROUTER_MODEL}.get(LLM_PROVIDER, "unknown")
        logger.info(f"LLM provider : {LLM_PROVIDER}")
        logger.info(f"Model        : {_model_name}")
    except ValueError as exc:
        logger.error(str(exc))
        sys.exit(1)

    # Load or create progress state
    progress = load_progress()
    completed: set[str] = set(progress.get("completed_universities", []))
    logger.info(
        f"Progress     : {len(completed)} done, "
        f"{len(progress.get('data', []))} records so far"
    )

    # Determine which universities still need processing
    pending = [u for u in UNIVERSITIES if u["name"] not in completed]

    if not pending:
        logger.info("All configured universities have already been processed.")
        final = _reconstruct_faculty_list(progress)
        save_output(final)
        logger.info(f"Output files refreshed — {len(final)} total records.")
        return

    logger.info(f"Pending      : {[u['name'] for u in pending]}")
    logger.info("")

    # Run extraction
    if MAX_PARALLEL > 1 and len(pending) > 1:
        logger.info(f"Mode: PARALLEL (max {MAX_PARALLEL} concurrent sessions)")
        await run_parallel(pending, llm, progress)
    else:
        logger.info("Mode: SEQUENTIAL")
        await run_sequential(pending, llm, progress)

    # Final report
    final = _reconstruct_faculty_list(progress)
    logger.info("")
    logger.info("=" * 64)
    logger.info(f"DONE — {len(final)} faculty records collected")
    logger.info(f"CSV  : {OUTPUT_DIR / 'faculty_data.csv'}")
    logger.info(f"JSON : {OUTPUT_DIR / 'faculty_data.json'}")
    logger.info("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
