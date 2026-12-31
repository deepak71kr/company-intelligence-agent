/**
 * Starts the agent when a company is added, and every 15 minutes as a safety net.
 *
 * Setup: in the Sheet, open Extensions > Apps Script, replace everything there with
 * this file and save. Choose "setUp" in the toolbar, click Run and approve it once.
 *
 * Anyone who can edit the Sheet can read this script, so it holds no token.
 */
const APP_URL = "https://company-intelligence-agent-i08p.onrender.com";

/** Run once by hand. Running it again replaces the triggers instead of adding more. */
function setUp() {
  ScriptApp.getProjectTriggers().forEach((trigger) => ScriptApp.deleteTrigger(trigger));
  ScriptApp.newTrigger("onSheetEdit").forSpreadsheet(SpreadsheetApp.getActive()).onEdit().create();
  ScriptApp.newTrigger("onTimer").timeBased().everyMinutes(15).create();
  startRun("sheet");
}

/** A simple onEdit() isn't allowed to call other websites, so setUp() installs this one. */
function onSheetEdit(event) {
  const sheet = event.range.getSheet();
  if (sheet.getIndex() !== 1 || event.range.getLastRow() < 2) return;

  const titles = sheet
    .getRange(1, event.range.getColumn(), 1, event.range.getNumColumns())
    .getDisplayValues()[0]
    .map((title) => title.trim().toLowerCase());
  if (titles.includes("company") || titles.includes("website")) startRun("sheet");
}

function onTimer() {
  startRun("schedule");
}

function startRun(trigger) {
  // The app may be asleep or have just finished a run, so try a few times.
  for (let attempt = 1; attempt <= 4; attempt++) {
    try {
      const response = UrlFetchApp.fetch(`${APP_URL}/api/run?trigger=${trigger}`, {
        method: "post",
        muteHttpExceptions: true,
      });
      console.log(`Attempt ${attempt}: HTTP ${response.getResponseCode()}`);
      if (response.getResponseCode() === 202) return;
    } catch (error) {
      console.warn(`Attempt ${attempt}: ${error.message}`);
    }
    Utilities.sleep(12000);
  }
  console.error("The app didn't answer. The next scheduled run will pick this up.");
}
