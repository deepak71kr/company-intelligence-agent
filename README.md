# Company Intelligence Agent

Add a company to a Google Sheet. The agent researches it on the public web, saves what it finds,
asks an AI for a judgment, and writes a reasoned verdict back into the same row.

**Try it:** [dashboard](https://deepak71kr.github.io/company-intelligence-agent/) ·
[live app](https://company-intelligence-agent-i08p.onrender.com) ·
[API docs](https://company-intelligence-agent-i08p.onrender.com/docs)

The live app sleeps when idle and can take a minute to wake. The dashboard always opens.

## Using the Sheet

- Type a name under **Company**. **Website** is optional, but helps when names are ambiguous.
- The row fills itself in, usually within a few minutes.
- Type `refresh` under **Status** to research a company again. It is picked up by the next run.

## What "fit" means

**A good fit is a company likely to buy AI automation services from an outside agency.**

Five checks are scored 0 (evidence against), 1 (mixed) or 2 (strong evidence for):

| Check | Good sign | Bad sign |
|---|---|---|
| Repetitive work | Large support, operations or data-entry teams | Little manual work |
| Growth | Hiring, funding, expansion | Layoffs, closures |
| Ability to pay | Real customers, steady business | No sign of revenue |
| Openness to tech | Modern tools, talks about AI | No digital presence |
| Need for outside help | Buys technology from partners or vendors | Builds its own AI |

The total, out of 10, gives the call: **Good fit** (7+), **Maybe** (4+) or **Not a fit**.

- **Deal-breakers:** a 0 for ability to pay or need for outside help rules out a Good fit, however
  strong the rest is. A rich, growing company that builds its own AI still won't buy.
- If fewer than three checks have evidence, or confidence ends up below 20%, the answer is
  **Not enough information**.

## How judgment stays grounded

The AI proposes; code decides ([`app/judge.py`](app/judge.py)).

- Every score needs an exact quote from a saved signal. Code looks the quote up, and a score with
  no real quote becomes "unknown".
- Confidence is capped by the number of independent sources: 40% for one, 65% for two, 90% for
  three or more. Each unknown check takes off another 10 points.
- The AI also gives its own overall call. If it differs from the scores, the more cautious call wins
  and confidence drops by 15 points.
- Signals the AI marks as being about a different company don't count.
- With no signals at all, no AI call is made, so there is nothing to invent.

## Architecture

```
Sheet edit ───┐
Timers ───────┼─► FastAPI ─► new rows ─► four sources ─► Postgres ─► AI judge ─► Postgres ─► Sheet
Run button ───┘                          (Playwright)               + code checks          + dashboard
```

More detail is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

### Signals

| Source | How | What it shows |
|---|---|---|
| Company website: home, careers, about | Real Chromium browser | Services, hiring, customers |
| Wikipedia article and fact box | API and real browser | Size, revenue, ownership |
| Google News headlines | RSS | Growth, layoffs, funding, technology partners |
| GitHub organisation | API | In-house engineering |

Only public pages are read. If a site shows a CAPTCHA or bot check, the agent records that and moves
on. It never tries to get past one.

## Why these tools

| Choice | Reason |
|---|---|
| Python, FastAPI | One language for the browser, AI and API; `/docs` lets anyone try the API |
| Playwright | Reads script-built sites that a plain HTTP call sees as empty |
| Neon Postgres | Real database with a lasting free plan; survives the host's restarts |
| Gemini, then Groq | Two free services, so one limit doesn't stop the run |
| Service account | The app can open only the Sheet shared with it, with no personal login |
| Render | Runs the Docker image for free |
| GitHub Pages | The free host sleeps when idle; this copy of the dashboard doesn't |
| GitHub Actions | Tests every push; a separate workflow starts the pipeline on a schedule |
| Google Apps Script | Starts a run the moment a row is added, and every 15 minutes, because GitHub's timer often runs late |

## When things go wrong

| Problem | What happens |
|---|---|
| A site is broken, slow or blocks robots | The failure is saved; other sources continue |
| Both AI services are at their limit | One retry after a pause, then signals are kept; the next run judges without researching again |
| A company fails unexpectedly | Others continue; it is retried, up to 3 times |
| The app restarts mid-run | The lock expires after 8 minutes and unfinished rows are picked up |
| The same company is added twice | One database record; both rows show the verdict |
| Rows are moved during a run | The Sheet is re-read before writing, so results follow the row |

## Run it yourself

Account setup is explained in [`docs/SETUP.md`](docs/SETUP.md). You need
[uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run playwright install --only-shell chromium
cp .env.example .env          # then fill it in
uv run uvicorn app.main:app   # open http://localhost:8000
uv run pytest                 # tests need no keys
```

## API

| Request | Purpose |
|---|---|
| `POST /api/run` | Start a run. Open to all, with a short cooldown |
| `GET /api/runs/{id}` | Progress and counts |
| `GET /api/companies` | All companies and verdicts |
| `GET /api/companies/{id}` | One company with every signal, including failures |
| `GET /api/diagnostics/browser` | Check that Chromium works on the host |

## Known limits and what I'd change next

- **Judging quality is not measured yet.** I'd label 30–50 companies by hand and score the prompt
  against them before trusting the thresholds.
- **Verdicts don't refresh.** I'd re-check each company monthly and show what changed.
- **Many large sites block automated browsers.** I'd add a licensed company-data source, not a
  workaround.
- **Companies are processed one at a time** because free hosting has little memory. With more, I'd
  use a job queue and several workers.
- **Anyone with the Sheet link can use up the free AI quota.** I'd add a daily limit.
- **Private-address checks have a small gap:** a hostile domain could change its address between the
  check and the visit. A filtering proxy would close it.
