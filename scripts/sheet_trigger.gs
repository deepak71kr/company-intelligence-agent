/**
 * Starts a run as soon as someone edits the Company or Website column.
 *
 * Setup: Extensions > Apps Script, paste this file, set APP_URL, save. Then open
 * Triggers > Add trigger: function "onSheetEdit", event source "From spreadsheet",
 * event type "On edit". A simple onEdit() can't call other websites, so the
 * trigger must be added there.
 *
 * Anyone who can edit the Sheet can read this script, so it holds no token.
 */
const APP_URL = "https://YOUR-APP.onrender.com";

function onSheetEdit(event) {
  const sheet = event.range.getSheet();
  if (sheet.getIndex() !== 1 || event.range.getLastRow() < 2) return;

  const first = event.range.getColumn();
  const titles = sheet
    .getRange(1, first, 1, event.range.getNumColumns())
    .getDisplayValues()[0]
    .map((title) => title.trim().toLowerCase());
  if (!titles.includes("company") && !titles.includes("website")) return;

  // The app may be asleep or have just finished a run, so try a few times.
  for (let attempt = 1; attempt <= 4; attempt++) {
    try {
      const response = UrlFetchApp.fetch(`${APP_URL}/api/run?trigger=sheet`, {
        method: "post",
        muteHttpExceptions: true,
      });
      if (response.getResponseCode() === 202) return;
      console.warn(`Attempt ${attempt}: HTTP ${response.getResponseCode()}`);
    } catch (error) {
      console.warn(`Attempt ${attempt}: ${error.message}`);
    }
    Utilities.sleep(12000);
  }
  console.error("The app didn't answer. The scheduled run will pick this row up.");
}
