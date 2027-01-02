// Read-only helper for the opt-in LinkedIn "account" read method. scripts/linkedin_account.py starts it with the folder of
// a dedicated Chrome profile and talks to it with one JSON object per line on stdin and stdout:
//   {"cmd":"search","url":"https://www.linkedin.com/jobs/search-results/?keywords=...&f_TPR=r259200"}
//   {"cmd":"detail","id":"4507562742"}
//   {"cmd":"login"}   opens the sign-in page and waits; the person types, this helper never does
//   {"cmd":"close"}
// What it never does: click, type, submit a form, call LinkedIn's API, or touch the person's everyday browser profile. It
// does not hide that it is automated: no custom user agent, no stealth plugin, no changed browser flags, no proxy.
// At the first 403/429/999, security check or sign-in page it answers {"blocked":true,...} and refuses every later page.
"use strict";
const readline = require("node:readline");

const HOST = "www.linkedin.com";
const PAGE_TIMEOUT = 45000;
const CONTENT_TIMEOUT = 20000;
const LOGIN_TIMEOUT = 15 * 60000;
const CARDS = '[role="button"][componentkey^="job-card-component-ref-"]';
const AD = '[data-testid="expandable-text-box"]';
const EMPTY_TEXT = /no (?:matching jobs|results|jobs) found|no matching jobs|we couldn.t find|(?<![\d,.])0 results\b/i;
const SIGNED_OUT = "logged out";

// ---- Pure functions (tested without a browser in tests/linkedin_read_driver.cjs) ----

function parsed(url) {
  try { return new URL(url); } catch { return null; }
}

// "results" or "job" for a page this helper may open; null for anything else.
function pageKind(url) {
  const u = parsed(url);
  if (!u || u.protocol !== "https:" || u.hostname !== HOST || u.username || u.password || u.port || u.hash) return null;
  if (/^\/jobs\/view\/\d{6,12}\/?$/.test(u.pathname)) return "job";
  return /^\/jobs\/search-results\/?$/.test(u.pathname) ? "results" : null;
}

function jobUrl(id) {
  return /^\d{6,12}$/.test(String(id)) ? `https://${HOST}/jobs/view/${id}/` : null;
}

// Reason string when LinkedIn said no; "" when it is an ordinary page.
function blockReason({ status, url, text = "", hasContent }) {
  if ([403, 429, 999].includes(status)) return `HTTP ${status}`;
  const path = (parsed(url) || {}).pathname || "";
  if (/^\/checkpoint(?:\/|$)/i.test(path)) return "security check";
  if (/^\/(?:login|uas|authwall|signup)(?:\/|$)/i.test(path)) return SIGNED_OUT;
  if (hasContent) return "";
  const head = String(text).slice(0, 3000);
  if (/captcha|quick security check|unusual activity|verify (?:that )?you(?: are|'re) (?:a )?human|temporarily restricted/i.test(head)) return "security check";
  return /^\s*(?:sign in|join linkedin)\b/i.test(head) ? SIGNED_OUT : "";
}

// Both functions below are self-contained: Playwright sends their source text into the page.
function extractCards(doc) {
  const clean = node => (node ? node.innerText || node.textContent || "" : "").replace(/[\s\u200b\u2060]+/g, " ").trim();
  const ads = new Map();
  for (const card of doc.querySelectorAll('[role="button"][componentkey^="job-card-component-ref-"]')) {
    const id = (card.getAttribute("componentkey").match(/-(\d{6,12})$/) || [])[1];
    if (!id || ads.has(id)) continue;
    const lines = [...card.querySelectorAll("p")];
    const heading = lines[0];
    const title = clean(heading && (heading.querySelector('span[aria-hidden="true"]') || heading)).replace(/\s*\(Verified job\)$/, "");
    if (!title) continue;
    const texts = lines.map(clean);
    ads.set(id, {
      id, title, company: texts[1] || "", location: texts[2] || "",
      listed: ((card.textContent || "").match(/\d+\s+(?:minute|hour|day|week|month)s?\s+ago/i) || [""])[0],
      salary: texts.slice(3).find(t => /\d.*(?:\/yr|\/hr|\/mo|AUD|\$)/i.test(t)) || "",
      easy_apply: texts.some(t => /^easy apply$/i.test(t)),
    });
  }
  const where = doc.querySelector('[data-view-name="job-search-location-picker"]');
  return { ads: [...ads.values()], where: where ? (where.getAttribute("aria-label") || "").replace(/^Location\s+/i, "") || clean(where) : "" };
}

function extractDetail(doc) {
  // LinkedIn's own wrapper names come and go between page loads; the visible heading above the text does not.
  const box = [...doc.querySelectorAll('[data-testid="expandable-text-box"]')].find(node => {
    for (let up = node.parentElement, n = 0; up && n < 4; up = up.parentElement, n++) {
      const heading = up.querySelector("h2");
      if (heading) return /^(?:about the job|acerca del empleo)$/i.test((heading.textContent || "").trim());
    }
    return false;
  });
  const body = box && (box.innerText || "").trim() ? box : null;
  const text = (doc.body && doc.body.innerText) || "";
  const before = text.split("About the job")[0].slice(0, 4000);
  const closed = /no longer accepting applications/i.test(before)
    || (!body && /job posting has been removed|job id provided may not be valid/i.test(text.slice(0, 4000)));
  let route = null;
  for (const link of doc.querySelectorAll("a[aria-label], button[aria-label]")) {
    const label = link.getAttribute("aria-label") || "";
    if (/^easy apply\b/i.test(label)) { route = "quick"; break; }
    if (/^apply\b/i.test(label)) { route = "external"; break; }
  }
  return { state: closed ? "closed" : body ? "open" : "unknown", adHtml: body ? String(body.innerHTML || "").slice(0, 400000) : "", route };
}

// ---- Browser side ----

let context, page;
let stopped = "";              // set at the first block: no page is opened after it
const profile = process.argv[2];

async function start() {
  if (context) return;
  const unavailable = message => Object.assign(new Error(message), { unavailable: true });
  let chromium;
  try {
    ({ chromium } = require("playwright"));
  } catch (error) {
    if (error.code !== "MODULE_NOT_FOUND") throw error;
    throw unavailable("Playwright is not installed. Run: job setup --apply-tools");
  }
  try {
    context = await chromium.launchPersistentContext(profile, { channel: "chrome", headless: false, viewport: null });
  } catch (error) {
    throw unavailable(`Chrome did not start: ${String(error.message).split("\n")[0].slice(0, 160)}`);
  }
  page = context.pages()[0] || await context.newPage();
}

async function shutdown() {
  const open = context;
  context = null;
  try { await open?.close(); } catch { /* already gone */ }
}

const signedIn = async () => (await context.cookies(`https://${HOST}`)).some(c => c.name === "li_at" && c.value);

async function load(url, kind, content) {
  if (stopped) return { blocked: true, reason: stopped };
  if (pageKind(url) !== kind) return { error: "page not allowed" };
  await start();
  const stop = reason => { stopped = reason; return { blocked: true, reason }; };
  if (!await signedIn()) return stop(SIGNED_OUT);           // nothing is requested without a session
  let response;
  try {
    response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: PAGE_TIMEOUT });
  } catch (error) {
    return { error: `page did not load: ${String(error.message).split("\n")[0].slice(0, 120)}` };
  }
  // The container appears before its text does, so wait for words, not for the element.
  await page.waitForFunction(selector => [...document.querySelectorAll(selector)].some(e => e.innerText.trim().length > 20),
    content, { timeout: CONTENT_TIMEOUT }).catch(() => {});
  await page.waitForTimeout(1500);
  const text = await page.evaluate(() => (document.body ? document.body.innerText : "")).catch(() => null);
  if (text === null) return { error: "page could not be read" };
  const reason = blockReason({ status: response ? response.status() : 0, url: page.url(), text, hasContent: await page.locator(content).count() > 0 });
  if (reason) return stop(reason);
  return pageKind(page.url()) === kind ? { ok: true, text } : { error: "LinkedIn sent the browser to a page this helper does not read" };
}

async function search(url) {
  const got = await load(url, "results", CARDS);
  if (!got.ok) return got;
  const read = await page.evaluate(`(${extractCards.toString()})(document)`).catch(() => null);
  return read ? { ok: true, ...read, empty: !read.ads.length && EMPTY_TEXT.test(got.text.slice(0, 4000)) } : { error: "page could not be read" };
}

async function detail(id) {
  const url = jobUrl(id);
  if (!url) return { error: "not a LinkedIn job id" };
  const got = await load(url, "job", AD);
  if (!got.ok) return got;
  // The text can arrive after the page: look again at the same page, never reload it.
  let read = null;
  for (let tries = 0; tries < 15; tries++) {
    read = await page.evaluate(`(${extractDetail.toString()})(document)`).catch(() => null);
    if (read && read.state !== "unknown") break;
    await page.waitForTimeout(1000);
  }
  return read ? { ok: true, ...read } : { error: "page could not be read" };
}

async function login() {
  await start();
  if (!await signedIn()) await page.goto(`https://${HOST}/login`, { waitUntil: "domcontentloaded", timeout: PAGE_TIMEOUT });
  for (const end = Date.now() + LOGIN_TIMEOUT; !await signedIn();) {
    if (Date.now() > end) return { error: "nobody signed in within 15 minutes" };
    await new Promise(done => setTimeout(done, 1500));
  }
  await new Promise(done => setTimeout(done, 5000));          // let LinkedIn finish its own redirect and save the session
  return { ok: true };
}

async function serve() {
  const finish = async () => { await shutdown(); process.exit(0); };
  process.on("SIGTERM", finish);
  process.on("SIGINT", finish);
  try {
    for await (const line of readline.createInterface({ input: process.stdin, crlfDelay: Infinity })) {
      let reply;
      try {
        const request = JSON.parse(line);
        if (request.cmd === "close") break;
        reply = request.cmd === "search" ? await search(String(request.url || "")) : request.cmd === "detail" ? await detail(request.id)
          : request.cmd === "login" ? await login() : { error: "unknown command" };
      } catch (error) {
        reply = { error: String(error.message || error).slice(0, 300), ...(error.unavailable ? { unavailable: true } : {}) };
      }
      process.stdout.write(JSON.stringify(reply) + "\n");
    }
  } finally {
    await shutdown();
  }
}

module.exports = { pageKind, jobUrl, blockReason, extractCards, extractDetail, EMPTY_TEXT };

if (require.main === module) {
  if (!profile) { console.error("missing profile folder"); process.exit(2); }
  serve().catch(error => { console.error(error.message); process.exitCode = 1; });
}
