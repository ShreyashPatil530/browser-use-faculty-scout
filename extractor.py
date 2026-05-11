"""
Browser agent logic using browser-use.

Architecture:
  - Agent: navigate → extract(links=True) → done("DONE")   (~3 steps)
  - Python reads from action_results[last substantial content].
    This avoids LLM output-token truncation (done() only carries "DONE").
  - Parser handles both multi-line block format and single-line format.
"""
import asyncio
import json
import re
import time
from pathlib import Path

from browser_use import Agent, BrowserProfile, BrowserSession

from config import (
    CAPTURE_SCREENSHOTS,
    MAX_AGENT_STEPS,
    MAX_RETRIES,
    SCREENSHOTS_DIR,
)
from models import FacultyData
from validator import is_duplicate, validate_faculty
from utils import logger, random_delay


class FacultyExtractor:
    """Extracts faculty data from one university in ~3 agent steps."""

    def __init__(self, university: dict, llm) -> None:
        self.university = university
        self.llm = llm
        self.collected_data: list[FacultyData] = []

    # ------------------------------------------------------------------
    # Task prompt
    # ------------------------------------------------------------------

    def _build_task_prompt(self) -> str:
        uni = self.university
        return f"""
You are a data extraction agent. Extract faculty information from one web page.

STEPS — follow exactly, nothing more:
1. Navigate to: {uni['url']}
2. Use the extract action with:
   - query = "faculty names, academic titles, research areas, and profile page links"
   - extract_links = True
3. Call done() with ONLY the single word: DONE

STRICT RULES:
- done() must contain ONLY the word DONE — no JSON, no list, no explanation.
- Do NOT scroll. Do NOT run extract more than once.
- If the page shows 404 or has no faculty names, still call done() with DONE.
"""

    # ------------------------------------------------------------------
    # Read extract-action content (NOT done() — avoids LLM truncation)
    # ------------------------------------------------------------------

    def _get_extract_content(self, result) -> str:
        """
        Return the text produced by the extract action.
        Scans action_results for the LAST entry with > 200 chars and newlines
        (navigate/scroll produce short single-line messages; extract produces
        multi-line structured output).
        Falls back to final_result() if nothing found.
        """
        best = ""
        try:
            for ar in result.action_results():
                content = getattr(ar, "extracted_content", "") or ""
                if getattr(ar, "is_done", False):
                    continue
                # Real extract output: long, multi-line
                if len(content) >= 200 and "\n" in content:
                    best = content  # keep the last qualifying one
        except Exception:
            pass

        if best:
            return best

        # Fallback: done() text (might just be "DONE")
        try:
            return result.final_result() or ""
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # Parser — handles multi-line blocks AND single-line formats
    # ------------------------------------------------------------------

    _URL_RE   = re.compile(r"https?://[^\s\)>\"\]]+")
    _EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
    _BOLD_RE  = re.compile(r"\*\*([^*]{3,70})\*\*")
    _SKIP_WORDS = frozenset(
        ["office", "department", "institute", "school", "center", "lab",
         "division", "program", "contact", "section", "committee",
         "title", "profile", "email", "research", "link", "note"]
    )

    def _parse_faculty_from_text(self, text: str) -> list[dict]:
        """
        Parses faculty data from the extract action's output.

        Handles two formats:
          Block (new):
            - **Sara Achour**
              - Title: Assistant Professor…
              - Research Areas: X; Y
              - Profile: [Link](url)

          Single-line (older):
            - Sara Achour: Assistant Professor…
            - Naomi Alterman, Assistant Teaching Professor
        """
        if not text:
            return []

        # ---- Try JSON array first (backward-compat if agent wrote JSON) ----
        json_match = re.search(r"\[[\s\S]+\]", text)
        if json_match:
            try:
                data = json.loads(json_match.group())
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    logger.info(f"Parsed {len(data)} records from JSON.")
                    return data
            except json.JSONDecodeError:
                pass

        # ---- Strategy 1: multi-line block format (**Bold Name** lines) ----
        results: list[dict] = []
        current: dict | None = None

        for raw_line in text.splitlines():
            stripped = raw_line.strip()

            # Detect a new faculty block: line contains **Name**
            bold_m = self._BOLD_RE.search(stripped)
            if bold_m:
                candidate = bold_m.group(1).strip()
                if self._is_valid_name(candidate):
                    if current and current.get("name"):
                        current.setdefault("title", "Professor")
                        results.append(current)
                    current = {"name": candidate}
                    # Also try to grab URL from same line (e.g. "[**Name**](url)")
                    url_m = self._URL_RE.search(stripped)
                    if url_m:
                        url = url_m.group().rstrip(".,)")
                        if self._looks_like_profile(url):
                            current["profile_url"] = url
                    continue

            if current is None:
                continue

            lower = stripped.lower()

            if lower.startswith(("title:", "- title:")):
                val = re.sub(r"^[-\s]*title:\s*", "", stripped, flags=re.IGNORECASE)
                val = val.strip().lstrip("* ")
                if val and "not provided" not in val.lower():
                    current["title"] = val

            elif "research" in lower and ":" in stripped and "area" in lower:
                ra_raw = stripped.split(":", 1)[1].strip()
                areas = [a.strip() for a in re.split(r"[;,]", ra_raw) if a.strip()]
                if areas:
                    current["research_areas"] = areas

            elif ("profile" in lower or "link" in lower) and not current.get("profile_url"):
                url_m = self._URL_RE.search(stripped)
                if url_m:
                    current["profile_url"] = url_m.group().rstrip(".,)")

            elif "email" in lower and not current.get("email"):
                email_m = self._EMAIL_RE.search(stripped)
                if email_m and "not provided" not in stripped.lower():
                    current["email"] = email_m.group()

            # Pick up any profile URL on a non-name line
            elif not current.get("profile_url"):
                url_m = self._URL_RE.search(stripped)
                if url_m:
                    url = url_m.group().rstrip(".,)")
                    if self._looks_like_profile(url):
                        current["profile_url"] = url

        # Save the last block
        if current and current.get("name"):
            current.setdefault("title", "Professor")
            results.append(current)

        if results:
            logger.info(f"Parsed {len(results)} records from multi-line blocks.")
            return results

        # ---- Strategy 2: single-line fallback ----
        results = []
        for raw_line in text.splitlines():
            raw = raw_line.strip()
            if not raw or len(raw) < 5:
                continue

            url_m = self._URL_RE.search(raw)
            profile_url = url_m.group().rstrip(".,)>\"'") if url_m else ""

            email_m = self._EMAIL_RE.search(raw)
            email = email_m.group() if email_m else ""

            # Clean line
            clean = self._URL_RE.sub("", raw)
            clean = self._EMAIL_RE.sub("", clean)
            clean = re.sub(r"\[([^\]]+)\]\([^\)]*\)", r"\1", clean)
            clean = re.sub(r"[\[\]\(\)*]", " ", clean)
            clean = clean.strip().lstrip("-•#>0123456789. |")
            clean = re.sub(r"\s{2,}", " ", clean).strip()

            if not clean or len(clean) < 4:
                continue

            name, title = "", ""
            if ": " in clean:
                parts = clean.split(": ", 1)
                name, title = parts[0].strip(), parts[1].strip()
            elif " - " in clean:
                parts = clean.split(" - ", 1)
                name, title = parts[0].strip(), parts[1].strip()
            elif ", " in clean and len(clean) > 10:
                parts = clean.split(", ", 1)
                name, title = parts[0].strip(), parts[1].strip()
            else:
                continue

            if not self._is_valid_name(name):
                continue

            record: dict = {"name": name, "title": title or "Professor"}
            if profile_url:
                record["profile_url"] = profile_url
            if email:
                record["email"] = email
            results.append(record)

        if results:
            logger.info(f"Parsed {len(results)} records from single-line fallback.")
        return results

    def _is_valid_name(self, name: str) -> bool:
        if not name or len(name) < 3 or len(name) > 70:
            return False
        if not name[0].isupper():
            return False
        if any(w in name.lower() for w in self._SKIP_WORDS):
            return False
        if re.search(r"[{}\[\]\"'=<>@]", name):
            return False
        return True

    @staticmethod
    def _looks_like_profile(url: str) -> bool:
        return any(seg in url for seg in ["/people/", "/faculty/", "/person/", "/profile/", "/~"])

    # ------------------------------------------------------------------
    # Save parsed records → FacultyData
    # ------------------------------------------------------------------

    def _save_parsed_records(self, raw_list: list[dict]) -> int:
        added = 0
        for item in raw_list:
            name = str(item.get("name", "")).strip()
            title = str(item.get("title", "Professor")).strip()
            if not name:
                continue
            record = FacultyData(
                name=name,
                email=str(item.get("email", "")).strip(),
                title=title or "Professor",
                department=self.university["department"],
                research_areas=item.get("research_areas", []),
                university=self.university["name"],
                profile_url=str(item.get("profile_url", "")).strip(),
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
        """Run the browser agent with up to MAX_RETRIES retries."""
        uni_name = self.university["name"]

        for attempt in range(MAX_RETRIES + 1):
            session: BrowserSession | None = None
            try:
                logger.info(f"[{uni_name}] Attempt {attempt + 1}/{MAX_RETRIES + 1}")
                await random_delay()

                profile = BrowserProfile(
                    headless=False,
                    disable_security=True,
                    minimum_wait_page_load_time=1.5,
                    wait_for_network_idle_page_load_time=3.0,
                    wait_between_actions=0.5,
                )
                session = BrowserSession(browser_profile=profile)

                agent = Agent(
                    task=self._build_task_prompt(),
                    llm=self.llm,
                    browser_session=session,
                    use_vision=False,
                    max_actions_per_step=2,
                )

                t0 = time.monotonic()
                result = await agent.run(max_steps=MAX_AGENT_STEPS)
                elapsed = time.monotonic() - t0

                extract_text = self._get_extract_content(result)
                raw_list = self._parse_faculty_from_text(extract_text)
                self._save_parsed_records(raw_list)

                if self.collected_data:
                    logger.info(
                        f"[{uni_name}] Done — {len(self.collected_data)} records in {elapsed:.0f}s."
                    )
                    if CAPTURE_SCREENSHOTS:
                        await self._save_screenshot(uni_name)
                    break

                if attempt < MAX_RETRIES:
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

    async def _save_screenshot(self, uni_name: str) -> None:
        """Take a fresh screenshot using its own headless browser — independent of the agent session."""
        from playwright.async_api import async_playwright

        try:
            dest_dir = Path(SCREENSHOTS_DIR) / uni_name.replace(" ", "_")
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / "final_state.png"

            async with async_playwright() as pw:
                # Try headless shell first; fall back to regular chromium if not installed
                try:
                    browser = await pw.chromium.launch(headless=True)
                except Exception:
                    browser = await pw.chromium.launch(
                        headless=False,
                        args=["--headless=new", "--no-sandbox", "--disable-dev-shm-usage"],
                    )
                try:
                    page = await browser.new_page()
                    await page.goto(
                        self.university["url"],
                        wait_until="domcontentloaded",
                        timeout=20000,
                    )
                    await page.screenshot(path=str(dest), full_page=False)
                    logger.info(f"Screenshot saved -> {dest}")
                finally:
                    await browser.close()

        except Exception as exc:
            logger.warning(f"Screenshot failed for {uni_name}: {exc}")
