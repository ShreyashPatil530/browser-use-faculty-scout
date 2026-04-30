"""
Central configuration for the Faculty Research Scout.
Edit UNIVERSITIES to add/remove targets. All other knobs are environment-driven.
"""
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Target universities
# ---------------------------------------------------------------------------
UNIVERSITIES: list[dict] = [
    {
        "name": "Stanford University",
        "url": "https://www.cs.stanford.edu/people/faculty",  # www. avoids redirect
        "department": "Computer Science",
    },
    {
        "name": "Carnegie Mellon University",
        "url": "https://www.cs.cmu.edu/directory/faculty",
        "department": "Computer Science",
    },
    {
        "name": "University of Washington",
        "url": "https://www.cs.washington.edu/people/faculty",
        "department": "Computer Science",
    },
    # ---- Add more universities below this line ----
    # {
    #     "name": "MIT",
    #     "url": "https://www.eecs.mit.edu/people/faculty-advisors/",
    #     "department": "Electrical Engineering & Computer Science",
    # },
]

# ---------------------------------------------------------------------------
# Delay / retry settings
# ---------------------------------------------------------------------------
DELAY_MIN: float = 2.0   # minimum seconds between requests
DELAY_MAX: float = 5.0   # maximum seconds between requests
MAX_RETRIES: int = 2      # retries per university on failure
MAX_AGENT_STEPS: int = 12   # new arch: navigate+extract+done = ~3 steps, 12 is generous cap

# ---------------------------------------------------------------------------
# File paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent
OUTPUT_DIR = BASE_DIR / "output"
PROGRESS_FILE = BASE_DIR / "progress.json"
SCREENSHOTS_DIR = BASE_DIR / "screenshots"
LOGS_DIR = BASE_DIR / "logs"

# ---------------------------------------------------------------------------
# LLM settings
# ---------------------------------------------------------------------------
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "openrouter").lower()
ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o")
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

# ---------------------------------------------------------------------------
# Parallel scraping
# ---------------------------------------------------------------------------
# Max simultaneous browser sessions (set to 1 for sequential)
MAX_PARALLEL: int = int(os.getenv("MAX_PARALLEL", "2"))

# ---------------------------------------------------------------------------
# Feature flags
# ---------------------------------------------------------------------------
CAPTURE_SCREENSHOTS: bool = os.getenv("CAPTURE_SCREENSHOTS", "true").lower() == "true"
RESPECT_ROBOTS_TXT: bool = os.getenv("RESPECT_ROBOTS_TXT", "true").lower() == "true"
