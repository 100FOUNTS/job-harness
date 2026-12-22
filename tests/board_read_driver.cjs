// Synthetic rendered pages, using the same small DOM interface as the SEEK driver.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const test = require("node:test");
const { BOARDS, EMPTY_TEXT, Reader, pageKind, jobUrl, blockReason, inspectPage } = require("../apply/board_read");

const element = (innerText = "", { attrs = {}, nodes = {}, innerHTML = "", visible = true } = {}) => ({
  innerText, innerHTML,
  getAttribute: key => attrs[key] ?? null,
  querySelector: sel => nodes[sel] ?? null,
  querySelectorAll: sel => nodes[sel] ?? [],
  checkVisibility: () => visible,
});
const page = (nodes, innerText = "", title = "Board results") => ({ ...element("", { nodes }), title, body: { innerText } });

test("Indeed cards use the public result ID and omit repeated and untitled cards", () => {
  const board = BOARDS.indeed;
  const card = element("Instrument Assistant\nEasily apply\nPosted 2 days ago", { nodes: {
    [board.company]: element("Example Workshop"), [board.location]: element("Perth WA"),
    [board.bullets]: [element("Calibrate instruments."), element(" ")],
  } });
  const link = { ...element(" Instrument Assistant ", { attrs: { "data-jk": "0000000000000001" } }), closest: () => card };
  const again = { ...link, getAttribute: key => (key === "data-jk" ? "0000000000000002" : null) };   // same title and employer
  const doc = page({ [board.cards]: [link, link, { ...link, innerText: "" }, again] });
  assert.deepEqual(inspectPage({ board, kind: "results" }, doc).ads, [{
    id: "0000000000000001", title: "Instrument Assistant", url: "", company: "Example Workshop", location: "Perth WA",
    work_type: "", listed: "Posted 2 days ago", teaser: "Calibrate instruments.", bullets: ["Calibrate instruments."], easy_apply: true,
  }]);
});

test("Jora cards preserve the slug and extract summary, contract badge and age", () => {
  const board = BOARDS.jora;
  const job = "/job/Instrument-Assistant-00000000000000000000000000000002";
  const card = (href) => element("", { nodes: {
    'a.job-link[href]': element("Instrument Assistant", { attrs: { href } }),
    [board.company]: element("Example Workshop"), [board.location]: element("Perth WA"),
    [board.listed]: element("Posted 4d ago"), [board.badge]: element("Quick apply"),
    [board.bullets]: [element("Inspect gauges."), element("Prepare reports."), element("Work outdoors.")],
    [".badges .-default-badge"]: [element("On-site"), element("Contract")],
  } });
  const doc = page({ [board.cards]: [card(job + "?sp=serp"), card(job), card("https://outside.example.test" + job)] }, "12 jobs");
  assert.deepEqual(inspectPage({ board, kind: "results" }, doc).ads, [{
    id: "00000000000000000000000000000002", title: "Instrument Assistant", url: "https://au.jora.com" + job,
    company: "Example Workshop", location: "Perth WA", work_type: "Contract", listed: "Posted 4d ago",
    teaser: "Inspect gauges. Prepare reports. Work outdoors.",
    bullets: ["Inspect gauges.", "Prepare reports.", "Work outdoors."], easy_apply: true,
  }]);
});

test("both ad selectors return only the visible ad HTML and identify empty results", () => {
  for (const board of Object.values(BOARDS)) {
    const body = element("Calibrate instruments.", { innerHTML: "<p>Calibrate instruments.</p>" });
    const doc = page({ [board.body]: body }, "Page heading\nCalibrate instruments.");
    assert.equal(inspectPage({ board, kind: "job" }, doc).adHtml, "<p>Calibrate instruments.</p>");
    assert.equal(inspectPage({ board, kind: "results" }, doc).hasContent, false);
    assert.equal(inspectPage({ board, kind: "job" }, page({}, "This job is no longer available")).closed, true);
  }
  assert.equal(EMPTY_TEXT.test("0 jobs – Instrument Assistant"), true);
  assert.equal(EMPTY_TEXT.test("20 jobs – Instrument Assistant"), false);
});

test("allow only the chosen host and page routes, and require a matching Jora id", () => {
  const { indeed, jora } = BOARDS;
  assert.equal(pageKind(indeed, "https://au.indeed.com/jobs?q=assistant"), "results");
  assert.equal(jobUrl(indeed, "sample_1"), "https://au.indeed.com/viewjob?jk=sample_1");
  assert.equal(pageKind(jora, "https://au.jora.com/j?q=assistant&p=3"), "results");
  assert.equal(pageKind(jora, "https://au.jora.com/job/Assistant-00000002"), "job");
  assert.equal(jobUrl(jora, "00000002", "https://au.jora.com/job/Assistant-00000002?sp=serp"), "https://au.jora.com/job/Assistant-00000002");
  assert.equal(jobUrl(jora, "00000003", "https://au.jora.com/job/Assistant-00000002"), null);
  for (const bad of ["http://au.indeed.com/jobs", "https://au.indeed.com:8443/jobs", "https://au.indeed.com/jobs#x",
    "https://au.indeed.com/jobs/../apply", "https://au.indeed.com/viewjob/apply", "https://au.indeed.com.example.test/jobs",
    "https://au.jora.com/j", "https://au.indeed.com/rc/clk?jk=sample_1", "about:blank"]) {
    assert.equal(pageKind(indeed, bad), null, bad);
  }
});

test("block detection covers HTTP, DOM challenges and sign-in walls", () => {
  const url = "https://au.indeed.com/jobs";
  for (const status of [403, 429]) assert.equal(blockReason({ url, status, hasContent: true }), `HTTP ${status}`);
  assert.equal(blockReason({ url, heading: "Just a moment…" }), "block or challenge page");
  assert.equal(blockReason({ url, heading: "Site\nSign in to continue" }), "sign-in wall");
  assert.equal(blockReason({ url, wall: true, hasContent: true }), "sign-in wall");
  assert.equal(blockReason({ url, challenge: true, hasContent: true }), "CAPTCHA or challenge");
  assert.equal(blockReason({ url, text: "Maintain access denied messages.", hasContent: true }), "");
});

test("an off-board document redirect is aborted, and the first block latches", async () => {
  const reader = new Reader(BOARDS.indeed);
  let calls = 0;
  reader.start = async () => {};
  reader.page = { goto: async () => { calls++; return { status: () => 429 }; }, url: () => "https://au.indeed.com/jobs",
    evaluate: async () => ({ text: "Try later", hasContent: false }) };
  const sent = [];
  const cdp = { send: async (cmd, fields) => sent.push([cmd, fields]) };
  await reader.checkRedirect(cdp, { requestId: "one", request: { url: reader.page.url() }, responseStatusCode: 302,
    responseHeaders: [{ name: "Location", value: "https://outside.example.test/jobs" }] });
  assert.deepEqual(sent, [["Fetch.failRequest", { requestId: "one", errorReason: "BlockedByClient" }]]);
  const blocked = { blocked: true, reason: "HTTP 429" };
  assert.deepEqual(await reader.dispatch({ cmd: "search", url: reader.page.url() }), blocked);
  assert.deepEqual(await reader.dispatch({ cmd: "detail", id: "sample_1" }), blocked);
  assert.equal(calls, 1);
});

test("the JSON-lines entry point rejects disallowed requests and closes without opening Chrome", () => {
  const lines = [{ cmd: "search", url: "https://outside.example.test/j" }, { cmd: "detail", id: "00000002" }, { cmd: "close" }];
  const result = spawnSync(process.execPath, [require.resolve("../apply/board_read"), "jora"], {
    input: lines.map(line => JSON.stringify(line)).join("\n") + "\n", encoding: "utf8", timeout: 5000,
  });
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(result.stdout.trim().split("\n").map(JSON.parse), [
    { error: "results page not allowed" }, { error: "ad page not allowed or unknown" }, { ok: true, closed: true },
  ]);
});
