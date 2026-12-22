// Signed-out, read-only Chrome helper. Run with one board name and exchange one JSON object per line.
// Commands: search with url, detail with id (Jora can also take its public ad url), close.
"use strict";
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");

const BOARDS = {
  indeed: {
    host: "au.indeed.com", results: /^\/jobs\/?$/, ad: /^\/viewjob\/?$/,
    cards: "a[data-jk]", body: "#jobDescriptionText, .simple-job-description-html",
    company: '[data-testid="company-name"]', location: '[data-testid="text-location"]',
    snippet: '[data-testid="belowJobSnippet"], .job-snippet', listed: '[data-testid="job-age"], .date',
    bullets: '[data-testid="belowJobSnippet"] li, .job-snippet li',
    badge: '[data-testid="indeedApply"], [data-testid="indeed-apply"]',
  },
  jora: {
    host: "au.jora.com", results: /^\/j\/?$/, ad: /^\/job\/[^/]+-([a-f0-9]{8,64})\/?$/i,
    cards: ".job-card.result", body: "#job-description-container, .job-description-container",
    company: ".job-company", location: ".job-location", snippet: ".job-abstract", listed: ".job-listed-date",
    bullets: ".job-abstract li", badge: ".-quick-apply-badge", workType: ".job-type",
  },
};
const INDEED_ID = /^[a-z0-9_-]+$/i;
const EMPTY_TEXT = /no matching jobs|no (?:jobs|results) found|(?:no jobs|couldn.t find) (?:match|any)|(?<![\d,.])0 jobs\b/i;
const WALL_PATH = /(?:^|\/)(?:oauth\d*|auth|log[-_]?in|sign[-_]?in|register|sign[-_]?up|accounts?)(?:\/|$)/i;
const CHALLENGE_PATH = /\/cdn-cgi\/challenge-platform(?:\/|$)/i;

function parsed(value, base) {
  try { return new URL(value, base); } catch { return null; }
}

function allowedUrl(board, value) {
  const u = parsed(value);
  return u && u.protocol === "https:" && u.hostname === board.host && !u.port && !u.hash
    && u.origin === `https://${board.host}` && u.href.startsWith(`${u.origin}/`) ? u : null;
}

function pageKind(board, value) {
  const u = allowedUrl(board, value);
  if (!u || /%(?:2f|5c|00)/i.test(u.pathname)) return null;
  if (board.ad.test(u.pathname)) return "job";
  return board.results.test(u.pathname) ? "results" : null;
}

function adId(board, value) {
  const u = allowedUrl(board, value);
  if (!u) return "";
  if (board === BOARDS.jora) return pageKind(board, value) === "job" ? board.ad.exec(u.pathname)[1] : "";
  const ids = u.searchParams.getAll(board.ad.test(u.pathname) ? "jk" : "vjk");
  return pageKind(board, value) && ids.length === 1 && INDEED_ID.test(ids[0]) ? ids[0] : "";
}

function jobUrl(board, id, url) {
  if (typeof id !== "string" || !id) return null;
  if (board === BOARDS.indeed) return INDEED_ID.test(id) ? `https://${board.host}/viewjob?jk=${id}` : null;
  return adId(board, url) === id ? `https://${board.host}${new URL(url).pathname}` : null;
}

function blockReason({ status, url, text = "", heading = "", hasContent, challenge, wall }) {
  if (status === 403 || status === 429) return `HTTP ${status}`;
  const u = parsed(url);
  if (challenge || (u && (u.hostname === "challenges.cloudflare.com" || CHALLENGE_PATH.test(u.pathname)))) {
    return "CAPTCHA or challenge";
  }
  if (wall || (u && (u.hostname === "secure.indeed.com" || WALL_PATH.test(u.pathname)))) return "sign-in wall";
  if (hasContent) return "";
  if (/captcha|are you a robot|press (?:and|&) hold|unusual traffic/i.test(`${heading}\n${text}`)) return "CAPTCHA or challenge";
  if (/you have been blocked|access denied|just a moment|attention required|checking your browser|verify (?:that )?you(?: are|'re) (?:a )?human|request (?:blocked|rejected)|security check|error 10(?:15|20)/i.test(`${heading}\n${text}`)) {
    return "block or challenge page";
  }
  if (/^\s*(?:sign in|log in)\b/im.test(heading) || /^\s*(?:sign in|log in)\b/i.test(text)) return "sign-in wall";
  return "";
}

// Self-contained because Playwright serialises this function and runs it against the rendered document.
function inspectPage({ board, kind }, doc = document) {
  const read = node => (node?.innerText || "").replace(/[\s\u200b\u2060]+/g, " ").trim();
  const pick = (root, selector) => selector ? read(root.querySelector(selector)) : "";
  const visible = node => node && (node.checkVisibility?.({ checkVisibilityCSS: true, checkOpacity: true }) ?? true);
  const body = doc.body?.innerText || "";
  const ads = new Map();
  const seen = new Set();
  const idPattern = board.host === "au.indeed.com" ? /^[a-z0-9_-]+$/i : null;
  for (const node of kind === "results" ? doc.querySelectorAll(board.cards) : []) {
    const card = idPattern ? node.closest(".job_seen_beacon, .cardOutline") : node;
    const link = idPattern ? node : node.querySelector('a.job-link[href]');
    const title = read(link);
    if (!card || !title) continue;
    let id, url;
    if (idPattern) {
      id = link.getAttribute("data-jk") || "";
      if (!idPattern.test(id)) continue;
    } else {
      try { url = new URL(link.getAttribute("href"), `https://${board.host}`); } catch { continue; }
      if (!url.href.startsWith(`https://${board.host}/`) || /%(?:2f|5c|00)/i.test(url.pathname)) continue;
      id = board.ad.exec(url.pathname)?.[1];
      if (!id) continue;
    }
    if (ads.has(id)) continue;
    const same = `${title}|${pick(card, board.company)}`.toLowerCase();       // Indeed repeats a listing as a second placement
    if (seen.has(same)) continue;
    seen.add(same);
    const bullets = [...card.querySelectorAll(board.bullets)].map(read).filter(Boolean).slice(0, 6);
    const text = card.innerText || "";
    const workType = pick(card, board.workType) || (idPattern ? "" : [...card.querySelectorAll(".badges .-default-badge")]
      .map(read).find(badge => /^(?:full[ -]time|part[ -]time|contract|casual|temporary|permanent|internship|volunteer|apprenticeship)$/i.test(badge)) || "");
    ads.set(id, {
      id, title, url: url ? `${url.origin}${url.pathname}` : "", company: pick(card, board.company),
      location: pick(card, board.location), work_type: workType,
      listed: pick(card, board.listed) || (idPattern ? text.match(/(?:\b(?:posted|active)\s+)?\b(?:just posted|today|\d+\s*\+?\s*(?:minutes?|hours?|days?|weeks?|[mhdw])\s+ago)\b/i)?.[0] || "" : ""),
      teaser: bullets.join(" ") || pick(card, board.snippet), bullets,
      easy_apply: visible(card.querySelector(board.badge)) || !!(idPattern && /^(?:easily apply|apply with indeed|indeed apply)$/im.test(text)),
    });
  }
  const description = kind === "job" ? doc.querySelector(board.body) : null;
  const adHtml = visible(description) ? String(description.innerHTML || "").slice(0, 400000) : "";
  const selected = kind === "job" && idPattern ? doc.querySelector('[data-jk][aria-pressed="true"]')?.getAttribute("data-jk") : null;
  const text = body.slice(0, 3000);
  const heading = [doc.title, pick(doc, "main h1, h1")].filter(Boolean).join("\n");
  const challenge = [...doc.querySelectorAll('iframe[src*="challenges.cloudflare.com"], iframe[src*="captcha"], .g-recaptcha, .h-captcha, #challenge-form')].some(visible);
  const wall = [...doc.querySelectorAll('[role="dialog"], [aria-modal="true"]')].some(node => visible(node)
    && /(?:sign|log) in to (?:continue|view|see|read)|sign in or create an account/i.test(read(node)));
  const closed = !adHtml && /this (?:job|ad) (?:has expired|is no longer (?:advertised|available))|job (?:is )?no longer available/i.test(text);
  return { ads: [...ads.values()], adHtml, selected, text, heading, challenge, wall, closed, hasContent: !!(ads.size || adHtml) };
}

class Reader {
  constructor(board) {
    this.board = board;
    this.links = new Map();
    this.block = "";
  }

  async start() {
    if (this.page) return;
    try {
      const { chromium } = require("playwright");
      this.profile = fs.mkdtempSync(path.join(os.tmpdir(), "board-read-"));
      this.context = await chromium.launchPersistentContext(this.profile, { channel: "chrome", headless: false });
      this.page = this.context.pages()[0] || await this.context.newPage();
      this.context.on("page", page => { if (page !== this.page) page.close().catch(() => {}); });
      await this.context.route("**/*", route => {
        const request = route.request();
        if (!request.isNavigationRequest() || (request.method() === "GET" && this.allow(request.url()))) return route.continue();
        return route.abort("blockedbyclient");
      });
      // Playwright routes the initial request only. Check Document redirect targets in Chrome before they are followed.
      const cdp = await this.context.newCDPSession(this.page);
      cdp.on("Fetch.requestPaused", event => this.checkRedirect(cdp, event).catch(() => {
        if (!this.page) return;
        this.failure = "Chrome's navigation guard stopped";
        return this.close();
      }));
      await cdp.send("Fetch.enable", { patterns: [{ resourceType: "Document", requestStage: "Response" }] });
    } catch (error) {
      await this.close();
      return { unavailable: true, error: error.code === "MODULE_NOT_FOUND"
        ? "Playwright is not installed. Run: job setup --apply-tools" : "Chrome or its navigation guard could not start" };
    }
  }

  allow(url) {
    this.block ||= blockReason({ url });
    return !this.block && !!pageKind(this.board, url);
  }

  async checkRedirect(cdp, { requestId, request, responseStatusCode, responseHeaders = [], responseErrorReason }) {
    this.block ||= blockReason({ status: responseStatusCode, url: request.url });
    const location = responseHeaders.find(header => header.name.toLowerCase() === "location");
    const target = location && responseStatusCode >= 300 && responseStatusCode < 400 && parsed(location.value, request.url);
    if (this.block || (target && !this.allow(target.href))) {
      await cdp.send("Fetch.failRequest", { requestId, errorReason: "BlockedByClient" });
    } else if (responseErrorReason) {
      await cdp.send("Fetch.continueRequest", { requestId });
    } else {
      await cdp.send("Fetch.continueResponse", { requestId });
    }
  }

  async load(url, kind, id) {
    const unavailable = await this.start();
    if (unavailable) return unavailable;
    let response;
    try {
      response = await this.page.goto(url, { waitUntil: "domcontentloaded", timeout: 45000 });
    } catch {
      if (this.block) return { blocked: true, reason: this.block };
      return this.failure ? { unavailable: true, error: this.failure } : { error: "page did not load" };
    }
    const status = response?.status() || 0;
    const deadline = Date.now() + 15000;
    do {
      const final = this.page?.url();
      const seen = await this.page?.evaluate(inspectPage, { board: this.board, kind }).catch(() => null);
      this.block ||= blockReason({ ...seen, status, url: final });
      if (this.block) return { blocked: true, reason: this.block };
      if (this.failure) return { unavailable: true, error: this.failure };
      const wrongAd = adId(this.board, final) !== id || (seen?.selected && seen.selected !== id);
      if (kind === "job" ? wrongAd : pageKind(this.board, final) !== kind) {
        return { error: "the board redirected to a different page" };
      }
      if (kind === "job" && (status === 404 || status === 410 || seen?.closed)) return { ok: true, state: "closed", adHtml: "" };
      if (status < 200 || status >= 300) return { error: `HTTP ${status}` };
      if (seen?.hasContent || (kind === "results" && EMPTY_TEXT.test(seen?.text || ""))) {
        return kind === "results" ? { ok: true, ads: seen.ads, empty: !seen.ads.length }
          : { ok: true, state: "open", adHtml: seen.adHtml };
      }
      await delay(250);
    } while (Date.now() < deadline);
    return kind === "job" ? { ok: true, state: "unknown", adHtml: "" } : { error: "no job cards found on the results page" };
  }

  async dispatch({ cmd, url, id } = {}) {
    if (this.block) return { blocked: true, reason: this.block };
    if (cmd === "search") {
      if (pageKind(this.board, url) !== "results") return { error: "results page not allowed" };
      const reply = await this.load(url, "results");
      for (const ad of reply.ads || []) if (ad.url) this.links.set(ad.id, ad.url);
      return reply;
    }
    if (cmd === "detail") {
      const target = jobUrl(this.board, id, url || this.links.get(id));
      return target ? this.load(target, "job", id) : { error: "ad page not allowed or unknown" };
    }
    return { error: "unknown command" };
  }

  removeProfile() {
    try {
      if (this.profile) fs.rmSync(this.profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
    } catch { /* best effort after Chrome exits */ }
    this.profile = null;
  }

  async close() {
    const context = this.context;
    this.context = this.page = null;
    try { await context?.close(); } catch { /* Chrome already stopped */ }
    this.removeProfile();
  }
}

async function serve(reader) {
  const finish = async () => { await reader.close(); process.exit(0); };
  process.on("SIGTERM", finish);
  process.on("SIGINT", finish);
  process.on("exit", () => reader.removeProfile());
  try {
    for await (const line of readline.createInterface({ input: process.stdin, crlfDelay: Infinity })) {
      let reply;
      try {
        const request = JSON.parse(line);
        if (request?.cmd === "close") {
          process.stdout.write('{"ok":true,"closed":true}\n');
          break;
        }
        reply = await reader.dispatch(request);
        if (reply.blocked) await reader.close();
      } catch { reply = { error: "the browser helper could not read this request or page" }; }
      process.stdout.write(JSON.stringify(reply) + "\n");
    }
  } finally { await reader.close(); }
}

module.exports = { BOARDS, EMPTY_TEXT, Reader, pageKind, jobUrl, blockReason, inspectPage };

if (require.main === module) {
  const name = process.argv[2];
  if (!Object.hasOwn(BOARDS, name)) process.exitCode = 1;
  else serve(new Reader(BOARDS[name])).catch(() => { process.exitCode = 1; });
}
