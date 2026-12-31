"use strict";

const API = window.API_BASE;
const CHECKS = [
  ["repetitive_work", "Repetitive work"],
  ["growth", "Growth"],
  ["ability_to_pay", "Can pay"],
  ["openness_to_tech", "Open to tech"],
  ["needs_outside_help", "Buys outside help"],
];
const VERDICTS = { "Good fit": "good", "Maybe": "maybe", "Not a fit": "bad", "Not enough information": "none" };
const SOURCES = { website: "Website", news: "News", wikipedia: "Wikipedia", github: "GitHub" };
const SCORES = { 2: "strong evidence for", 1: "mixed evidence", 0: "evidence against", none: "nothing found" };

const byId = (id) => document.getElementById(id);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const signals = new Map();
let companies = [];
let filter = null;
let openId = Number(location.hash.slice(1)) || null;

// Text always goes in as text, never as HTML, because it comes from other websites.
function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

function link(url, text) {
  if (!/^https?:\/\//i.test(url || "")) return text;
  const node = element("a", "", text);
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

function hostname(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function ball(score) {
  const node = element("i", "ball");
  node.dataset.score = score ?? "none";
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", SCORES[score ?? "none"]);
  return node;
}

function shortDate(iso) {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

function companyRow(company) {
  const { verdict } = company;
  const name = element("button", "name", company.name);
  name.type = "button";
  name.setAttribute("aria-expanded", String(company.id === openId));
  const row = element("tr", "row", element("td", "company", name, element("span", "site", hostname(company.website))));
  if (company.status === "done" && verdict) {
    const scores = Object.fromEntries(verdict.checks.map((check) => [check.name, check.score]));
    row.append(
      element("td", `verdict ${VERDICTS[verdict.fit]}`, verdict.fit),
      element("td", "number", `${verdict.confidence}%`),
      ...CHECKS.map(([key]) => element("td", "check", ball(scores[key]))),
      element("td", "date number", shortDate(verdict.created_at)),
    );
  } else {
    const waiting = element("td", "verdict none", company.status === "failed" ? "Failed" : "In progress");
    waiting.colSpan = 8;
    row.append(waiting);
  }
  row.addEventListener("click", (event) => {
    if (!event.target.closest("a")) toggle(company.id);
  });
  return row;
}

function sourceList(found) {
  const list = element("ul", "sources");
  for (const [key, label] of Object.entries(SOURCES)) {
    const all = found.filter((signal) => signal.source === key);
    const read = all.filter((signal) => signal.ok).length;
    const unit = key === "news" ? "headline" : "page";
    const failure = all.find((signal) => !signal.ok);
    const result = read ? `${read} ${unit}${read === 1 ? "" : "s"} read` : failure?.error || "not checked";
    list.append(element("li", "", `${label}: ${result}`));
  }
  return list;
}

function detailRow(company) {
  const { verdict } = company;
  const about = element("div", "",
    element("h2", "", "Reasoning"), element("p", "", verdict.reasoning),
    element("h2", "", "Ask them"), element("p", "", verdict.follow_up_question));
  const found = signals.get(company.id);
  if (found) about.append(element("h2", "", "Where we looked"), sourceList(found));

  const evidence = element("dl", "evidence");
  for (const [key, label] of CHECKS) {
    const check = verdict.checks.find((item) => item.name === key);
    const answer = element("dd", "", check.explanation);
    for (const item of check.evidence) {
      const place = item.source === "website" ? hostname(item.url) : SOURCES[item.source];
      answer.append(element("br"), element("q", "", item.quote), " ", link(item.url, place));
    }
    evidence.append(element("div", "", ball(check.score), element("dt", "", label), answer));
  }
  const cell = element("td", "", element("div", "file", about, evidence));
  cell.colSpan = 9;
  return element("tr", "detail", cell);
}

function filterButton(label, value, count) {
  const node = element("button", "", `${label} ${count}`);
  node.type = "button";
  node.setAttribute("aria-pressed", String(filter === value));
  node.addEventListener("click", () => {
    filter = value;
    render();
  });
  return node;
}

function render() {
  const focused = document.activeElement?.closest(".row, #filters")
    ? document.activeElement.textContent : null;
  const count = (fit) => companies.filter((company) => company.verdict?.fit === fit).length;
  byId("filters").replaceChildren(
    filterButton("All", null, companies.length),
    ...Object.keys(VERDICTS).filter(count).map((fit) => filterButton(fit, fit, count(fit))),
  );
  const rows = companies
    .filter((company) => !filter || company.verdict?.fit === filter)
    .flatMap((company) => {
      const open = company.id === openId && company.status === "done" && company.verdict;
      return open ? [companyRow(company), detailRow(company)] : [companyRow(company)];
    });
  if (!rows.length) {
    const cell = element("td", "empty", "No companies yet. Add one to the Google Sheet.");
    cell.colSpan = 9;
    rows.push(element("tr", "", cell));
  }
  byId("companies").replaceChildren(...rows);
  if (focused) {
    [...document.querySelectorAll(".name, #filters button")]
      .find((node) => node.textContent === focused)?.focus({ preventScroll: true });
  }
}

async function toggle(id) {
  openId = openId === id ? null : id;
  history.replaceState(null, "", openId ? `#${id}` : location.pathname);
  render();
  await loadSignals(openId);
}

async function loadSignals(id) {
  if (!id || signals.has(id)) return;
  try {
    signals.set(id, (await request(`${API}/api/companies/${id}`)).signals);
    if (openId === id) render();
  } catch {
    // The verdict and its evidence are already on screen, so this part can wait.
  }
}

async function request(path, options = {}, seconds = 90) {
  const response = await fetch(path, { ...options, signal: AbortSignal.timeout(seconds * 1000) });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `The server answered ${response.status}`);
  }
  return response.json();
}

function say(text) {
  byId("status").textContent = text;
}

function show(latest) {
  if (JSON.stringify(latest) === JSON.stringify(companies) && companies.length) return;
  companies = latest;
  signals.clear();
  render();
  loadSignals(openId);
}

async function refresh() {
  show(await request(`${API}/api/companies`));
  say(`Up to date at ${new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`);
}

async function load() {
  byId("run").disabled = true;
  if (API) {
    // GitHub Pages: show the last saved results at once while the backend wakes up.
    const saved = await request("results.json", {}, 10).catch(() => null);
    if (saved) show(saved);
    say(saved ? "Saved results. Connecting, up to a minute" : "Connecting, up to a minute");
  }
  try {
    await refresh();
  } catch (error) {
    say(`Can't reach the agent (${error.message}). Reload to try again.`);
  } finally {
    byId("run").disabled = false;
  }
}

byId("run").addEventListener("click", async () => {
  byId("run").disabled = true;
  say("Reading the sheet");
  try {
    const { run_id: id } = await request(`${API}/api/run?trigger=button`, { method: "POST" });
    let run;
    do {
      await pause(4000);
      run = await request(`${API}/api/runs/${id}`);
      show(await request(`${API}/api/companies`));
    } while (run.status === "running");
    const { judged = 0, waiting = 0, failed = 0 } = run.counts;
    const notes = [judged ? `${judged} new` : "Nothing new in the sheet"];
    if (waiting) notes.push(`${waiting} waiting for the AI service`);
    if (failed) notes.push(`${failed} to retry`);
    say(run.status === "finished" ? notes.join(", ") : "The run stopped early and will be retried");
  } catch (error) {
    say(error.message);
  } finally {
    byId("run").disabled = false;
  }
});

byId("columns").append(
  element("th", "", "Company"), element("th", "verdict", "Verdict"),
  element("th", "number confidence", "Confidence"),
  ...CHECKS.map(([, label]) => element("th", "check", label)), element("th", "number judged", "Judged"),
);
byId("docs").href = `${API}/docs`;
load();
