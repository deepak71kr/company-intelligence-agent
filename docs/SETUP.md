# Setup

Everything here has a free plan. Don't add a payment card. Keep keys in `.env` and in the host's
secret settings, never in Git.

## 1. Neon (database)
1. Sign up at neon.com and create a project, in Singapore if offered.
2. Click **Connect**, turn **connection pooling off**, and copy the connection string.
3. Save it as `DATABASE_URL`.

## 2. AI keys
1. **Gemini:** aistudio.google.com → **Get API key**. Save it as `GEMINI_API_KEY`.
2. **Groq:** console.groq.com → **API Keys**. Save it as `GROQ_API_KEY`.

One is enough; with both, Groq is the backup. If a model is renamed, set `GEMINI_MODEL` or
`GROQ_MODEL`.

## 3. Google Sheet
1. Create an empty Google Sheet. The app adds the column titles on its first run.
2. At console.cloud.google.com, create a project and enable the **Google Sheets API**.
3. **IAM & Admin → Service Accounts → Create**. It needs no roles.
4. Open it → **Keys → Add key → JSON**. Keep the file outside this folder.
5. Share the Sheet with the service account's email as **Editor**.
6. Save the Sheet's link as `SHEET_ID`, and the key file's path as `GOOGLE_SERVICE_ACCOUNT_JSON`.

## 4. Pipeline token
Any long random text, saved as `PIPELINE_TOKEN`:

```sh
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 5. Render (host)
1. **New → Web Service** → connect the GitHub repo.
2. Language **Docker**, region **Singapore**, instance type **Free**, health check path `/health`.
3. Under **Environment**, add every value from `.env`. For `GOOGLE_SERVICE_ACCOUNT_JSON`, paste the
   file's **whole content** instead of its path.
4. Deploy, then open `https://YOUR-APP.onrender.com/api/diagnostics/browser`. It should say
   `"ok": true`.

## 6. GitHub
1. **Settings → Pages** → set the source to **GitHub Actions**.
2. **Settings → Secrets and variables → Actions** → add `PIPELINE_URL` (the Render address, with no
   slash at the end) and `PIPELINE_TOKEN`.
3. **Actions → Pipeline → Run workflow** once to check it. After that it runs every 15 minutes.

## 7. Instant trigger
1. In the Sheet, open **Extensions → Apps Script** and paste `scripts/sheet_trigger.gs`.
2. Set `APP_URL` to the Render address and save.
3. **Triggers → Add trigger**: function `onSheetEdit`, from spreadsheet, **On edit**. Approve it.

Now add a company to the Sheet. Its status should change to "Researching…" and then "Done".
