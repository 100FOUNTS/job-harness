// Read-only helper for the opt-in SEEK "browser" read method. scripts/seek_browser.py starts it and talks to it with
// one JSON object per line on stdin and stdout:
//   {"cmd":"search","url":"https://au.seek.com/gis-jobs/in-Western-Australia-WA?daterange=7&sortmode=ListedDate"}
//   {"cmd":"detail","id":"12345678"}
//   {"cmd":"close"}
// What it does: opens the installed Chrome with a throwaway, signed-out profile (deleted when it ends), loads one public
// SEEK page per command and reads the rendered page. What it never does: click, type, submit a form, call SEEK's API or
// GraphQL, run fetch from the page, sign in, or touch the person's own browser profile or cookies. It does not hide that
// it is automated: no custom user agent, no stealth plugin, no changed browser flags, no proxy.
// At the first 403/429, Cloudflare page, CAPTCHA or login wall it answers {"blocked":true,...} and refuses every later
// page in this process.
"use strict";
const readline = require("node:readline");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const HOSTS = new Set(["au.seek.com", "www.seek.com.au"]);
const RESULTS_PATH = /^\/[A-Za-z0-9%._~-]+-jobs(?:\/in-[A-Za-z0-9%._~-]+)?\/?$/;
const JOB_PATH = /^\/job\/\d{1,12}\/?$/;
const LOGIN_PATH = /^\/(?:oauth|login|sign-?in|register|signup|account)(?:\/|$)/i;
const CARD = "article, [data-automation=\"normalJob\"]";
const AD = "[data-automation=\"jobAdDetails\"]";
const PAGE_TIMEOUT = 45000;
const CONTENT_TIMEOUT = 15000;

// ---- Pure functions (tested without a browser in tests/seek_read_driver.cjs) ----

// "results" or "job" for a page this helper may open; null for anything else. The query string is not judged: SEEK adds
// its own parameters when it redirects. No other host, scheme, credentials, port or fragment is accepted.
function pageKind(url) {
  let u;
  try { u = new URL(url); } catch { return null; }
  if (u.protocol !== "https:" || !HOSTS.has(u.hostname) || u.username || u.password || (u.port && u.port !== "443") || u.hash) return null;
  if (JOB_PATH.test(u.pathname)) return "job";
  if (RESULTS_PATH.test(u.pathname)) return "results";
  return null;
}

function safeHost(url) {
  try { return new URL(url).hostname; } catch { return ""; }
}

function jobUrl(id) {
  return /^\d{1,12}$/.test(String(id)) ? `https://au.seek.com/job/${id}` : null;
}

const BLOCK_TEXT = /you have been blocked|access denied|just a moment|attention required|checking your browser|verify (?:that )?you(?: are|'re) (?:a )?human|enable javascript and cookies|request (?:blocked|rejected)|security check|error 10(?:15|20)/i;
// "0 jobs" only as a whole number: the heading of a page that still says "10 jobs" is not an empty result.
const EMPTY_TEXT = /no matching|no results|couldn.t find|(?<![\d,.])0 jobs\b/i;
const CAPTCHA_TEXT = /captcha|are you a robot|press (?:and|&) hold|unusual traffic/i;

// Reason string when the page is a block, challenge, CAPTCHA or login wall; "" when it is an ordinary page.
// `hasContent` is true when real job cards or an ad body were found: a block page never has them.
function blockReason({ status, url, text, hasContent, challenge }) {
  if (status === 403 || status === 429) return `HTTP ${status}`;
  let path = "";
  try { const u = new URL(url); path = u.pathname; } catch { /* leave empty */ }
  if (LOGIN_PATH.test(path)) return "login wall";
  if (hasContent) return "";
  const head = String(text || "").slice(0, 3000);
  if (challenge || CAPTCHA_TEXT.test(head)) return "CAPTCHA or challenge";
  if (BLOCK_TEXT.test(head)) return "Cloudflare block or challenge page";
  if (/^\s*(?:sign in|log in)\b/i.test(head)) return "login wall";
  return "";
}

// Job cards from a results page. `doc` is the page document (or anything with the same querySelector methods).
// Self-contained on purpose: Playwright sends its source text into the page. Both functions below are sent together.
function extractCards(doc) {
  // The work type is not in a labelled element; cards say it in a sentence: "This is a full time job".
  const workType = full => {
    const m = String(full).match(/This is an? ([A-Za-z][A-Za-z \/-]{2,40}?) job\b/i);
    return m ? m[1].charAt(0).toUpperCase() + m[1].slice(1).toLowerCase() : "";
  };
  const seen = new Set();
  const out = [];
  for (const card of doc.querySelectorAll("article, [data-automation=\"normalJob\"]")) {
    const text = names => {
      for (const n of [].concat(names)) {
        const v = (card.querySelector(`[data-automation="${n}"]`)?.innerText || "").trim();
        if (v) return v;
      }
      return "";
    };
    const link = card.querySelector('a[href*="/job/"]')?.getAttribute("href") || "";
    const id = (link.match(/\/job\/(\d+)/) || [])[1] || "";
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const bullets = [...(card.querySelectorAll("ul li") || [])].map(li => (li.innerText || "").trim()).filter(Boolean).slice(0, 6);
    out.push({
      id, title: text("jobTitle"), company: text("jobCompany"), location: text("jobLocation"),
      listed: text("jobListingDate"), teaser: text("jobShortDescription"), salary: text("jobSalary"),
      classification: text(["jobClassification", "jobSubClassification"]), work_type: workType(card.innerText || ""),
      bullets,
    });
  }
  return out;
}

// What the apply control says. "quick" = SEEK's own form, "external" = the employer's site, null = cannot tell.
function classifyApply(control) {
  if (!control) return null;
  const label = String(control.text || "").replace(/[\s\u200b\u2060]+/g, " ").trim();
  if (/quick apply/i.test(label)) return "quick";
  if (/employer'?s? (?:site|website)|(?:company|employer) (?:site|website)|apply (?:on|at|via) (?:the )?(?:company|employer)|external/i.test(label)) return "external";
  // Seen live: SEEK's own form says "Quick apply"; a plain "Apply" that opens a new tab goes to the employer's site.
  if (/^apply$/i.test(label) && control.target === "_blank") return "external";
  if (control.href) {
    let u;
    try { u = new URL(control.href, "https://au.seek.com/"); } catch { return null; }
    if (!HOSTS.has(u.hostname) && !/(^|\.)seek\.com(\.au)?$/i.test(u.hostname)) return "external";
  }
  return null;
}

// The ad body, the facts around it and the state of the page, from an ad page document. Self-contained like extractCards.
function extractDetail(doc) {
  const pick = sel => (doc.querySelector(sel)?.innerText || "").trim();
  const body = doc.querySelector('[data-automation="jobAdDetails"]');
  const control = doc.querySelector('[data-automation="job-detail-apply"]');
  const apply = control ? {
    text: (control.innerText || control.textContent || "").trim().slice(0, 80),
    href: (control.getAttribute && control.getAttribute("href")) || "", target: (control.getAttribute && control.getAttribute("target")) || "",
  } : null;
  const bodyText = (doc.body && doc.body.innerText) || "";
  const expired = !!doc.querySelector('[data-automation="expiredJobPage"]')
    || /this job is no longer advertised|no longer advertised|this job has (?:expired|closed)|job (?:is )?no longer available/i.test(bodyText.slice(0, 4000));
  return {
    state: body ? "open" : expired ? "closed" : "unknown",
    adHtml: body ? String(body.innerHTML || "").slice(0, 400000) : "",
    title: pick('[data-automation="job-detail-title"]') || pick("h1"),
    company: pick('[data-automation="advertiser-name"]'),
    location: pick('[data-automation="job-detail-location"]'),
    salary: pick('[data-automation="job-detail-salary"]'),
    apply,
  };
}

// ---- Browser side ----

let context, page, profile;
let stopped = false;           // set at the first block: no page is opened after it
let ending = false;

async function start() {
  if (context) return;
  let chromium;
  try {
    ({ chromium } = require("playwright"));
  } catch (error) {
    if (error.code !== "MODULE_NOT_FOUND") throw error;
    const failure = new Error("Playwright is not installed. Run: job setup --apply-tools");
    failure.unavailable = true;
    throw failure;
  }
  profile = fs.mkdtempSync(path.join(os.tmpdir(), "seek-read-"));
  try {
    context = await chromium.launchPersistentContext(profile, { channel: "chrome", headless: false });
  } catch (error) {
    removeProfile();
    const failure = new Error(/executable doesn't exist|not found|install/i.test(String(error.message))
      ? "Google Chrome is not installed (or Playwright cannot find it)." : `Chrome did not start: ${String(error.message).split("\n")[0]}`);
    failure.unavailable = true;
    throw failure;
  }
  // A page may only be navigated (also by a redirect or a frame) to SEEK's own hosts. Images, scripts and fonts that the
  // page itself loads are not restricted: the page is SEEK's, the profile is empty and nothing of the person is in it.
  await context.route("**/*", route => {
    const request = route.request();
    if (request.isNavigationRequest() && !HOSTS.has(safeHost(request.url()))) return route.abort("blockedbyclient");
    return route.continue();
  });
  page = context.pages()[0] || await context.newPage();
  context.on("page", other => { if (other !== page) other.close().catch(() => {}); });
}

function removeProfile() {
  if (!profile) return;
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 }); } catch { /* best effort */ }
  profile = null;
}

async function shutdown() {
  if (ending) return;
  ending = true;
  try { await context?.close(); } catch { /* already gone */ }
  context = null;
  removeProfile();
}

// Load one allowed page and read it. Never clicks. Returns {blocked}, {error} or {ok, ...}.
async function load(url, kind, wantContent) {
  if (stopped) return { blocked: true, reason: "stopped after an earlier block" };
  if (pageKind(url) !== kind) return { error: "page not allowed" };
  await start();
  let response = null;
  try {
    response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: PAGE_TIMEOUT });
  } catch (error) {
    return { error: `page did not load: ${String(error.message).split("\n")[0].slice(0, 120)}` };
  }
  await page.waitForSelector(wantContent, { timeout: CONTENT_TIMEOUT }).catch(() => {});
  const final = page.url();
  const seen = await page.evaluate(({ card, ad }) => ({
    text: document.body ? document.body.innerText : "",
    // Real content is an ad body or a card that links to an ad: a bare <article> on a challenge page is not content.
    hasContent: !!document.querySelector(ad) || [...document.querySelectorAll(card)].some(c => c.querySelector('a[href*="/job/"]')),
    challenge: !!document.querySelector('iframe[src*="challenges.cloudflare.com"], iframe[src*="captcha"], .g-recaptcha, .h-captcha, #challenge-form'),
  }), { card: CARD, ad: AD }).catch(() => null);
  if (!seen) return { error: "page could not be read" };
  const reason = blockReason({ status: response ? response.status() : 0, url: final, text: seen.text, hasContent: seen.hasContent, challenge: seen.challenge });
  if (reason) {
    stopped = true;
    return { blocked: true, reason };
  }
  if (pageKind(final) !== kind && !(kind === "job" && pageKind(final) === "results")) return { error: "SEEK sent the browser to a page this helper does not read" };
  return { ok: true, status: response ? response.status() : 0, text: seen.text };
}

async function search(url) {
  const got = await load(url, "results", CARD);
  if (!got.ok) return got;
  const ads = await page.evaluate(`(${extractCards.toString()})(document)`).catch(() => null);
  if (!ads) return { error: "page could not be read" };
  return { ok: true, ads, empty: !ads.length && EMPTY_TEXT.test(got.text.slice(0, 3000)) };
}

async function detail(id) {
  const url = jobUrl(id);
  if (!url) return { error: "not a SEEK job id" };
  const got = await load(url, "job", AD);
  if (!got.ok) return got;
  const read = await page.evaluate(`(${extractDetail.toString()})(document)`).catch(() => null);
  if (!read) return { error: "page could not be read" };
  return { ok: true, ...read, route: read.state === "open" ? classifyApply(read.apply) : null };
}

async function dispatch(request) {
  const cmd = request && request.cmd;
  if (cmd === "search") return search(String(request.url || ""));
  if (cmd === "detail") return detail(request.id);
  return { error: "unknown command" };
}

async function serve() {
  const finish = async () => { await shutdown(); process.exit(0); };
  process.on("SIGTERM", finish);
  process.on("SIGINT", finish);
  process.on("exit", removeProfile);
  process.on("uncaughtException", error => { console.error(error.message); finish(); });
  try {
    for await (const line of readline.createInterface({ input: process.stdin, crlfDelay: Infinity })) {
      let request;
      let reply;
      try {
        request = JSON.parse(line);
        if (request && request.cmd === "close") {
          process.stdout.write(JSON.stringify({ ok: true, closed: true }) + "\n");
          break;
        }
        reply = await dispatch(request);
      } catch (error) {
        reply = { error: String(error.message || error).slice(0, 300), ...(error.unavailable ? { unavailable: true } : {}) };
      }
      process.stdout.write(JSON.stringify(reply) + "\n");
    }
  } finally {
    await shutdown();
  }
}

module.exports = { EMPTY_TEXT, safeHost, pageKind, jobUrl, blockReason, extractCards, extractDetail, classifyApply };

if (require.main === module) {
  serve().catch(error => { console.error(error.message); process.exitCode = 1; });
}
