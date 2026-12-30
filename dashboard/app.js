"use strict";

const API = window.API_BASE;
const LABELS = {
  repetitive_work: "Repetitive work",
  growth: "Growth",
  ability_to_pay: "Ability to pay",
  openness_to_tech: "Openness to tech",
  needs_outside_help: "Need for outside help",
};
const TONES = { "Good fit": "good", "Maybe": "maybe", "Not a fit": "bad" };
const statusLine = document.getElementById("status");
const list = document.getElementById("companies");
const runButton = document.getElementById("run");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Text always goes in as text, never as HTML, because it comes from other websites.
function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

function link(url, text) {
  if (!/^https?:\/\//i.test(url || "")) return document.createTextNode(text);
  const node = element("a", "", text);
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

function evidenceList(checks) {
  const items = element("dl");
  for (const check of checks) {
    const score = check.score === null ? "unknown" : `${check.score}/2`;
    items.append(element("dt", "", `${LABELS[check.name]}: ${score}`));
    const body = element("dd", "", check.explanation);
    for (const item of check.evidence) {
      body.append(element("blockquote", "", `“${item.quote}” `, link(item.url, item.source)));
    }
    items.append(body);
  }
  return items;
}

function card(company) {
  const verdict = company.verdict;
  const title = element("div", "title", element("h2", "", link(company.website, company.name)));
  if (!verdict) {
    title.append(element("span", "fit unknown", company.status === "failed" ? "Failed" : "Pending"));
    return element("article", "", title);
  }
  const tone = TONES[verdict.fit] || "unknown";
  title.append(element("span", `fit ${tone}`, `${verdict.fit} · ${verdict.confidence}% confident`));
  const judged = new Date(verdict.created_at).toLocaleString();
  return element(
    "article", "", title,
    element("p", "", verdict.reasoning),
    element("p", "question", element("strong", "", "Ask them: "), verdict.follow_up_question),
    element("details", "", element("summary", "", "Evidence"), evidenceList(verdict.checks)),
    element("p", "meta", `Judged ${judged} by ${verdict.model}`),
  );
}

function show(companies) {
  const open = new Set([...list.querySelectorAll("details[open]")].map((d) => d.dataset.id));
  list.replaceChildren(...companies.map((company) => {
    const node = card(company);
    const details = node.querySelector("details");
    if (details) {
      details.dataset.id = company.id;
      details.open = open.has(String(company.id));
    }
    return node;
  }));
}

async function request(path, options = {}, seconds = 90) {
  const response = await fetch(path, { ...options, signal: AbortSignal.timeout(seconds * 1000) });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `The server answered ${response.status}`);
  }
  return response.json();
}

async function refresh() {
  const companies = await request(`${API}/api/companies`);
  show(companies);
  statusLine.textContent = companies.length
    ? `${companies.length} ${companies.length === 1 ? "company" : "companies"} researched. Add more in the Google Sheet.`
    : "No companies yet. Add one to the Google Sheet and it will appear here.";
}

async function load() {
  runButton.disabled = true;
  if (API) {
    // GitHub Pages: show the last saved results at once while the backend wakes up.
    const saved = await request("results.json", {}, 10).catch(() => null);
    if (saved) show(saved);
    statusLine.textContent = saved
      ? "Showing saved results. Starting the agent, up to 1 minute…"
      : "Starting the agent, up to 1 minute…";
  }
  try {
    await refresh();
  } catch (error) {
    statusLine.textContent = `The agent isn't reachable: ${error.message}. Reload to try again.`;
  } finally {
    runButton.disabled = false;
  }
}

runButton.addEventListener("click", async () => {
  runButton.disabled = true;
  statusLine.textContent = "Checking the Sheet for new companies…";
  try {
    const { run_id: id } = await request(`${API}/api/run?trigger=button`, { method: "POST" });
    let run;
    do {
      await pause(4000);
      run = await request(`${API}/api/runs/${id}`);
      show(await request(`${API}/api/companies`));
    } while (run.status === "running");
    await refresh();
    const { judged = 0, waiting = 0, failed = 0 } = run.counts;
    const notes = [`${judged} new`];
    if (waiting) notes.push(`${waiting} waiting for the AI service`);
    if (failed) notes.push(`${failed} will be retried`);
    statusLine.textContent = run.status === "finished"
      ? `Run finished: ${notes.join(", ")}.`
      : `The run stopped early (${run.error || run.status}). It will be retried automatically.`;
  } catch (error) {
    statusLine.textContent = error.message;
  } finally {
    runButton.disabled = false;
  }
});

document.getElementById("docs").href = `${API}/docs`;
load();
