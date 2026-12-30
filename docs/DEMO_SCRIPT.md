# Demo video outline (3–5 minutes)

Before recording: open the dashboard once so Render is awake, and close any tab that shows keys.

1. **You (20 s).** Who you are and why this role interests you.
2. **The idea (30 s).** Companies go in, judgment comes out. Explain what "fit" means here.
3. **Live run (60 s).** Add a company to the Sheet. Show "Researching…" appear without a click.
   Use one you tested earlier, and add a made-up company too.
4. **While it runs (45 s).** Show the README diagram: four sources, database, AI, code checks, Sheet.
5. **The verdict (45 s).** Open it in the dashboard and follow one quote to its source. Show the
   made-up company: "Not enough information", with 0% confidence and nothing invented.
6. **Failure (30 s).** Open `/api/companies/{id}` for a company whose site blocks robots. Point to the
   recorded failure and the verdict that still came through.
7. **Automation (20 s).** GitHub Actions: CI on each push, and the scheduled Pipeline runs.
8. **What's next (20 s).** Measure judging quality, refresh verdicts, add a daily limit.

Be ready to explain: why code sets the final call instead of the AI, why the browser is needed, why
Postgres and not only the Sheet, and what happens when the AI limit is reached.
