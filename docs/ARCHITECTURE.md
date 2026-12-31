# Company-intelligence agent: architecture

**Goal:** a company added to a Google Sheet gets a reasoned verdict in the same row, with no manual help. Due 31 Dec 2026, end of day. Free tiers only.

## Flow
```
 Sheet edit script ─┐
 GitHub timer ──────┼─► FastAPI app ─► read Sheet ─► new or unfinished rows
 "Run now" button ──┘                                       │
                                                            ▼
               ┌──────────────┬───────────────┬─────────────┐
          Playwright     Google News      Wikipedia/      GitHub
          (website)          RSS           Wikidata         API
               └──────────────┴───────┬───────┴─────────────┘
                                      ▼
                             Postgres: signals
                                      ▼
                       AI judge (Gemini, then Groq)
                                      ▼
                     Code checks citations and confidence
                                      ▼
                             Postgres: verdicts
                                      ▼
                          Google Sheet + dashboard
```

## Tech stack and why
- **Python 3.12:** one language for the browser, AI and API work
- **FastAPI, Uvicorn:** small API with automatic docs that reviewers can try
- **Pydantic, pydantic-settings:** validate the AI's answer and load settings
- **Playwright with Chromium:** the required real browser automation
- **httpx, feedparser, tenacity:** web calls, news feeds and retries
- **Neon Postgres, SQLAlchemy, psycopg:** a real database that survives restarts
- **gspread, google-auth:** Sheet access through a service account
- **Google Apps Script:** starts a run when the Sheet is edited
- **google-genai (Gemini), groq (backup):** two free AI services, so one limit doesn't stop us
- **HTML, CSS, JavaScript:** simple dashboard with no build step
- **pytest, respx, Ruff:** tests, fake web responses and code checks
- **Docker, GitHub Actions, GitHub Pages, Render:** packaging, automation, dashboard and backend hosting

## Folders
```
app/          main.py (API), service.py (starts runs), pipeline.py (one run), research.py,
              judge.py, sheet.py, db.py, models.py, identity.py, config.py, diagnostics.py
app/sources/  browser.py, website.py, wikipedia.py, news.py, github.py, common.py
dashboard/    index.html, style.css, app.js, config.js
scripts/      sheet_trigger.gs
tests/
docs/         ARCHITECTURE.md, SETUP.md, DEMO_SCRIPT.md
.github/workflows/  ci.yml, pipeline.yml
```

## Sheet columns
- **You fill:** Company, Website (optional)
- **The app fills:** Status, Fit, Confidence, Evidence, Follow-up question, Updated at

## Database
- **companies:** name, website, status, attempts, last error
- **aliases:** each known domain or cleaned name, pointing to one company. Its unique key is what
  prevents duplicates.
- **signals:** company, source, URL, text found or error, time
- **verdicts:** company, fit, confidence, five checks with quotes, reasoning, question, AI model
- **runs:** trigger, status, counts, start and finish
- **run_lock:** one row that lets a single run work at a time, with an expiry

A website identifies a company more reliably than its name, so rows with different websites stay
separate even if the names match.

## API
- `POST /api/run`: start a run
- `GET /api/runs/{id}`: check a run
- `GET /api/companies` and `GET /api/companies/{id}`: list results, or see one with its evidence
- `GET /health`: check the app is up

## How it judges
**Fit:** the company is likely to buy AI automation services from an outside agency.
- The AI scores five checks from 0 to 2: repetitive work, growth, ability to pay, openness to tech,
  need for outside help.
- Each score needs an exact quote from a saved signal. Code checks the quote; without a real one, the
  check becomes "unknown".
- The score is scaled to 10 using the known checks. **Good fit:** 7 or more. **Maybe:** 4 or more.
  **Not a fit:** below 4.
- **Deal-breakers:** a 0 for ability to pay or need for outside help rules out a Good fit.
- **Disagreement:** if the AI's overall call differs from the scores, the more cautious one wins and
  confidence drops by 15 points.
- **Not enough information:** fewer than three checks have evidence, or confidence is below 20%.
- **Confidence limit by sources:** one = 40%, two = 65%, three or more = 90%, minus 10 points for each
  unknown check.

## When something fails
- **One source fails:** record it and use the others.
- **Gemini hits its limit:** use Groq. If both fail, retry on the next run.
- **Sheet write fails:** keep the verdict and send it again without another AI call.
- **App restarts mid-run:** the lock expires and unfinished rows are picked up again.
- **Same company added twice:** one database record, and both rows show its verdict.

## Hosting on Render's free tier
- Render sleeps after 15 minutes without traffic and can take up to a minute to wake.
- The dashboard is on GitHub Pages, so it always opens. It shows the last saved results while the backend wakes.
- Sheet edits, the GitHub timer and dashboard visits all wake the backend.
- Runs are kept short, and the GitHub workflow follows each one it starts, so Render doesn't sleep in the middle.
- Nothing important is stored on Render's disk; all results are in Neon.
- If Chromium needs too much memory, the browser step runs in GitHub Actions.

## Safety
- Keys stay in `.env` and in host or GitHub secrets, never in Git or the Sheet script.
- The public run trigger is rate-limited.
- Website text is untrusted data, private network addresses are blocked, and Sheet values are written as plain text.
