"""
Browser agent logic using browser-use.

Token-efficient architecture:
  - Agent does: navigate → extract → done(JSON)  (~3 steps, ~8K tokens)
  - Python parses the JSON from done() and saves records directly
  - No per-record LLM calls (old approach burned 100K+ tokens per university)
"""
import asyncio
import json
import logging
import re
import time
from pathlib import Path

from browser_use import Agent, BrowserProfile, BrowserSession, Controller

from config import (
    CAPTURE_SCREENSHOTS,
    MAX_AGENT_STEPS,
    MAX_RETRIES,
    SCREENSHOTS_DIR,
)
from models import FacultyData
from validator import is_duplicate, validate_faculty
from utils import logger, random_delay

# Wait when Groq TPD limit is hit (rolling ~32-min window).
_RATE_LIMIT_WAIT_SEC = 35 * 60
# If agent finishes in <90s with 0 records, treat as rate-limit hit.
_FAST_FAIL_THRESHOLD_SEC = 90


class FacultyExtractor:
    """
    Extracts faculty data from one university in ~3 agent steps.

    Strategy:
      1. Agent navigates to faculty list page.
      2. Agent extracts all names/titles with the `extract` action.
      3. Agent returns ALL data as a JSON array inside done().
      4. Python parses the JSON — no LLM calls per record.
    """

    def __init__(self, university: dict, llm) -> None:
        self.university = university
        self.llm = llm
        self.collected_data: list[FacultyData] = []

    # ------------------------------------------------------------------
    # Task prompt — agent returns JSON, does NOT call save one-by-one
    # ------------------------------------------------------------------

    def _build_task_prompt(self) -> str:
        uni = self.university
        return f"""
You are a data extraction agent. Your ONLY job is to extract faculty names and titles.

1. Navigate to: {uni['url']}
2. Wait 2 seconds for the page to load.
3. Use the extract action with query "faculty names and titles" to get the faculty list.
4. Call done() with ALL faculty formatted as a JSON array EXACTLY like this:

[
  {{"name": "Full Name", "title": "Their Academic Title"}},
  {{"name": "Second Person", "title": "Their Title"}},
  ...
]

RULES:
- Include EVERY faculty member from the extracted list — do not truncate.
- Output ONLY the JSON array in done(), no other text before or after.
- If the page has more faculty below (pagination/load more), scroll down and extract again before calling done().
- Do this in as few steps as possible.
"""

    # ------------------------------------------------------------------
    # Parse the agent's done() output
    # ------------------------------------------------------------------

    def _get_final_answer(self, result) -> str:
        """Extract the text from the agent's done() call."""
        try:
            text = result.final_result()
            return text or ""
        except Exception:
            return ""

    def _parse_faculty_from_text(self, text: str) -> list[dict]:
        """
        Parse faculty list from agent's final answer.
        Tries JSON first, falls back to line-by-line parsing.
        """
        if not text:
            return []

        # Try to find a JSON array anywhere in the text
        match = re.search(r"\[[\s\S]*?\]", text)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, list) and data:
                    logger.info(f"Parsed {len(data)} records from JSON output.")
                    return data
            except json.JSONDecodeError:
                pass

        # Fallback: parse "Name - Title" or "Name, Title" lines
        results = []
        for line in text.splitlines():
            line = line.strip().lstrip("-•*0123456789. )")
            if not line or len(line) < 5:
                continue
            if " - " in line:
                parts = line.split(" - ", 1)
                results.append({"name": parts[0].strip(), "title": parts[1].strip()})
            elif ", " in line and len(line) > 15:
                parts = line.split(", ", 1)
                results.append({"name": parts[0].strip(), "title": parts[1].strip()})

        if results:
            logger.info(f"Parsed {len(results)} records from text fallback.")
        return results

    def _save_parsed_records(self, raw_list: list[dict]) -> int:
        """Convert raw dicts to FacultyData, validate, and add to collected_data."""
        added = 0
        for item in raw_list:
            name = str(item.get("name", "")).strip()
            title = str(item.get("title", "Professor")).strip()
            if not name:
                continue
            record = FacultyData(
                name=name,
                email="",
                title=title or "Professor",
                department=self.university["department"],
                research_areas=[],
                university=self.university["name"],
                profile_url=self.university["url"],
            )
            validated = validate_faculty(record)
            if validated and not is_duplicate(validated, self.collected_data):
                self.collected_data.append(validated)
                added += 1
                logger.info(
                    f"[{len(self.collected_data):>3}] SAVED  {validated.name:<40s} | {validated.title[:60]}"
                )
        return added

    # ------------------------------------------------------------------
    # Main extraction loop
    # ------------------------------------------------------------------

    async def extract(self) -> list[FacultyData]:
        """
        Run the browser agent with up to MAX_RETRIES retries.
        Detects Groq TPD rate-limit (0 records + fast failure) and waits.
        """
        uni_name = self.university["name"]

        for attempt in range(MAX_RETRIES + 1):
            session: BrowserSession | None = None
            try:
                logger.info(
                    f"[{uni_name}] Attempt {attempt + 1}/{MAX_RETRIES + 1}"
                )
                await random_delay()

                profile = BrowserProfile(
                    headless=False,
                    disable_security=True,
                    minimum_wait_page_load_time=3.0,
                    wait_for_network_idle_page_load_time=6.0,
                    wait_between_actions=2.0,
                )
                session = BrowserSession(browser_profile=profile)

                agent = Agent(
                    task=self._build_task_prompt(),
                    llm=self.llm,
                    browser_session=session,
                    use_vision=False,
                    max_actions_per_step=2,  # navigate + extract in one shot
                )

                t0 = time.monotonic()
                result = await agent.run(max_steps=MAX_AGENT_STEPS)
                elapsed = time.monotonic() - t0

                # Parse the agent's final JSON answer
                final_text = self._get_final_answer(result)
                raw_list = self._parse_faculty_from_text(final_text)
                added = self._save_parsed_records(raw_list)

                if self.collected_data:
                    logger.info(
                        f"[{uni_name}] Done — {len(self.collected_data)} records "
                        f"in {elapsed:.0f}s."
                    )
                    if CAPTURE_SCREENSHOTS:
                        await self._save_screenshot(session, uni_name)
                    break  # success

                # 0 records: detect rate-limit vs genuine failure
                if elapsed < _FAST_FAIL_THRESHOLD_SEC and attempt < MAX_RETRIES:
                    wait_min = _RATE_LIMIT_WAIT_SEC // 60
                    logger.warning(
                        f"[{uni_name}] 0 records in {elapsed:.0f}s — Groq TPD limit "
                        f"likely hit. Waiting {wait_min} min before retry "
                        f"({attempt + 1}/{MAX_RETRIES + 1})..."
                    )
                    await asyncio.sleep(_RATE_LIMIT_WAIT_SEC)
                elif attempt < MAX_RETRIES:
                    logger.warning(
                        f"[{uni_name}] 0 records after {elapsed:.0f}s — retrying in 10s..."
                    )
                    await asyncio.sleep(10)
                else:
                    logger.error(
                        f"[{uni_name}] All {MAX_RETRIES + 1} attempts returned 0 records."
                    )

            except Exception as exc:
                logger.error(f"[{uni_name}] Attempt {attempt + 1} raised: {exc}")
                if attempt < MAX_RETRIES:
                    backoff = (attempt + 1) * 5
                    logger.info(f"Retrying in {backoff}s...")
                    await asyncio.sleep(backoff)
                else:
                    logger.error(f"[{uni_name}] All retries exhausted.")
            finally:
                if session is not None:
                    try:
                        await session.kill()
                    except Exception:
                        pass

        return self.collected_data

    # ------------------------------------------------------------------
    # Screenshot helper
    # ------------------------------------------------------------------

    async def _save_screenshot(self, session: BrowserSession, uni_name: str) -> None:
        try:
            dest_dir = Path(SCREENSHOTS_DIR) / uni_name.replace(" ", "_")
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / "final_state.png"
            page = await session.get_current_page()
            if page:
                await page.screenshot(path=str(dest), full_page=True)
                logger.info(f"Screenshot saved -> {dest}")
        except Exception as exc:
            logger.warning(f"Screenshot failed for {uni_name}: {exc}")
