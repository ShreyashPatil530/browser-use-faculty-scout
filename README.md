<div align="center">

# 🎓 Faculty Research Scout
### Day 8 — Browser-Use AI Agent Series

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white"/>
  <img src="https://img.shields.io/badge/browser--use-0.11.13-FF6B6B?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/Playwright-Chromium-2EAD33?style=for-the-badge&logo=playwright&logoColor=white"/>
  <img src="https://img.shields.io/badge/OpenRouter-GPT--4o--mini-412991?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge"/>
</p>

> **An AI agent that autonomously browses university CS department pages and extracts structured faculty data — names, emails, and research areas — using LLM-powered browser automation.**

</div>

---

## 📌 What This Project Does

The Faculty Research Scout sends an AI agent into real university websites. The agent:
1. Opens the target university's CS faculty page in a real Chromium browser
2. Reads the DOM like a human would read the page
3. Identifies faculty listings, extracts names, emails, and research interests
4. Validates and structures the data into clean JSON + CSV output

No scraping selectors. No XPath. The LLM figures out the page structure itself.

---

## 🗂️ Project Structure

```
day8-faculty-scout/
├── main.py              ← Entry point: LLM factory + parallel orchestration
├── config.py            ← University targets + all settings
├── extractor.py         ← FacultyScout class (browser-use agent per university)
├── models.py            ← Pydantic models: FacultyRecord, UniversityResult
├── validator.py         ← Data validation and deduplication
├── utils.py             ← Logging, JSON/CSV output helpers
├── requirements.txt     ← Python dependencies
├── .env.example         ← Template for environment variables
├── output/
│   ├── faculty_data.json
│   └── faculty_data.csv
├── screenshots/         ← Final browser state per university
└── logs/                ← Timestamped run logs
```

---

## 🔄 Process Flow

```mermaid
flowchart TD
    A([▶ python main.py]) --> B[Load .env + Config]
    B --> C[build_llm\nOpenRouter → GPT-4o-mini]
    C --> D{Universities Queue\nStanford · CMU · UW}

    D --> E1[FacultyScout\nStanford]
    D --> E2[FacultyScout\nCMU]
    D --> E3[FacultyScout\nUW]

    subgraph agent ["browser-use Agent Loop  (per university)"]
        E1 & E2 & E3 --> F[BrowserProfile\nheadless · waits · security-off]
        F --> G[BrowserSession\nPlaywright Chromium]
        G --> H[Navigate to Faculty URL]
        H --> I[DOM Extraction\nAll elements + attributes]
        I --> J[LLM Call\nGPT-4o-mini]
        J --> K{Parse Faculty\nname · email · research}
        K -->|More pages| H
        K -->|Done| L[done — structured result]
    end

    L --> M[FacultyRecord\nPydantic validation]
    M --> N[Validator\ndeduplicate · email-check]
    N --> O[Merge all universities]
    O --> P1[(output/faculty_data.json)]
    O --> P2[(output/faculty_data.csv)]
    O --> Q[Screenshot saved]
    O --> R[Log file saved]

    style agent fill:#1a1a2e,stroke:#4a9eff,color:#fff
    style A fill:#00b894,color:#fff
    style P1 fill:#6c5ce7,color:#fff
    style P2 fill:#6c5ce7,color:#fff
```

---

## 🛠️ Tech Stack

<table>
<thead>
<tr><th>Technology</th><th>Version</th><th>Why Used</th></tr>
</thead>
<tbody>
<tr>
<td><b>browser-use</b></td>
<td>0.11.13</td>
<td>AI agent framework that connects LLMs to real browser control. Handles DOM extraction, element clicking, navigation — without needing manual CSS selectors.</td>
</tr>
<tr>
<td><b>Playwright</b></td>
<td>1.x</td>
<td>Underlies browser-use. Drives Chromium browser, handles iframes, JavaScript rendering, and page screenshots.</td>
</tr>
<tr>
<td><b>OpenRouter API</b></td>
<td>—</td>
<td>Single API endpoint that routes to 200+ LLM providers. Used here for GPT-4o-mini access without a direct OpenAI account.</td>
</tr>
<tr>
<td><b>openai/gpt-4o-mini</b></td>
<td>—</td>
<td>Fast, cheap, capable model. Excellent at reading web page DOM and extracting structured fields from noisy HTML text. Supports tool calling needed by browser-use.</td>
</tr>
<tr>
<td><b>Pydantic v2</b></td>
<td>2.x</td>
<td>Data validation for extracted faculty records. Ensures emails are valid format, names are non-empty, no duplicate entries survive to output.</td>
</tr>
<tr>
<td><b>asyncio</b></td>
<td>stdlib</td>
<td>Runs up to 3 university scrapers in parallel. Each university gets its own browser session, significantly cutting total runtime.</td>
</tr>
<tr>
<td><b>pandas</b></td>
<td>2.x</td>
<td>One-line DataFrame → CSV export. Keeps output code minimal.</td>
</tr>
<tr>
<td><b>python-dotenv</b></td>
<td>1.x</td>
<td>Loads API keys from .env file — keeps secrets out of code.</td>
</tr>
</tbody>
</table>

---

## ⚙️ Setup & Run

### 1. Install dependencies
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure environment
```bash
cp .env.example .env
```
Edit `.env`:
```env
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-v1-your-key-here
OPENROUTER_MODEL=openai/gpt-4o-mini
MAX_PARALLEL=3
```

### 3. Add/remove target universities
Edit `config.py`:
```python
UNIVERSITIES = [
    {
        "name": "Stanford University",
        "url": "https://www.cs.stanford.edu/people/faculty",
        "department": "Computer Science",
    },
    # Add more here...
]
```

### 4. Run
```bash
python main.py
```

---

## 📊 Output Format

### `output/faculty_data.json`
```json
[
  {
    "name": "Andrew Ng",
    "email": "ang@cs.stanford.edu",
    "research_areas": ["Machine Learning", "Deep Learning", "AI"],
    "university": "Stanford University",
    "department": "Computer Science",
    "profile_url": "https://...",
    "timestamp": "2026-05-01T19:32:00"
  }
]
```

### `output/faculty_data.csv`
| name | email | research_areas | university | department |
|------|-------|----------------|------------|------------|
| Andrew Ng | ang@... | Machine Learning, Deep Learning | Stanford | Computer Science |

---

## 🔧 Configuration Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENROUTER_MODEL` | `openai/gpt-4o-mini` | LLM model to use |
| `MAX_PARALLEL` | `2` | Simultaneous browser sessions |
| `MAX_AGENT_STEPS` | `12` | Max steps per university agent |
| `MAX_RETRIES` | `2` | Retries on hard error |
| `CAPTURE_SCREENSHOTS` | `true` | Save final browser state |
| `HEADLESS` | `false` | Hide browser window |

---

## 🎯 Key Design Decisions

| Decision | Reason |
|----------|--------|
| **One agent per university** | Isolation — one site crash doesn't affect others |
| **Parallel execution (asyncio)** | 3 universities simultaneously → 3× faster |
| **No hardcoded CSS selectors** | LLM reads DOM naturally → works on any faculty page layout |
| **Pydantic validation** | Catches malformed emails, empty names before they reach CSV |
| **Results saved after every site** | Partial runs are recoverable if agent crashes mid-way |

---

## 📸 Example Screenshot

The agent captures a screenshot of the final browser state for each university at `screenshots/<UniversityName>/final_state.png`.

---

<div align="center">

---

### 👨‍💻 Author

<a href="https://shreyash-orpin.vercel.app/" target="_blank">
  <img src="https://img.shields.io/badge/Shreyash_Patil-Portfolio-0A66C2?style=for-the-badge&logo=vercel&logoColor=white"/>
</a>

**Shreyash Patil** — Built as Day 8 of a browser-use AI agent series

<sub>Uses OpenRouter free tier · Playwright · browser-use 0.11.13</sub>

</div>
