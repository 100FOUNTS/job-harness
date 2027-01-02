"use strict";
const test = require("node:test");
const assert = require("node:assert");
const r = require("../apply/linkedin_read.js");

test("only results and ad pages on www.linkedin.com may be opened", () => {
  assert.equal(r.pageKind("https://www.linkedin.com/jobs/search-results/?keywords=hse"), "results");
  assert.equal(r.pageKind("https://www.linkedin.com/jobs/view/4507562742/"), "job");
  for (const bad of ["http://www.linkedin.com/jobs/view/4507562742/", "https://linkedin.com.evil.test/jobs/view/4507562742/",
    "https://www.linkedin.com/feed/", "https://www.linkedin.com/messaging/", "https://u:p@www.linkedin.com/jobs/view/4507562742/", "nonsense"]) {
    assert.equal(r.pageKind(bad), null, bad);
  }
  assert.equal(r.jobUrl("4507562742"), "https://www.linkedin.com/jobs/view/4507562742/");
  assert.equal(r.jobUrl("../feed"), null);
});

test("refusals, security checks and closed sessions stop the reading", () => {
  const url = "https://www.linkedin.com/jobs/search-results/";
  assert.equal(r.blockReason({ status: 429, url, hasContent: true }), "HTTP 429");
  assert.equal(r.blockReason({ status: 999, url }), "HTTP 999");
  assert.equal(r.blockReason({ status: 200, url: "https://www.linkedin.com/checkpoint/challenge/x" }), "security check");
  assert.equal(r.blockReason({ status: 200, url: "https://www.linkedin.com/authwall?x=1" }), "logged out");
  assert.equal(r.blockReason({ status: 200, url, text: "Let's do a quick security check" }), "security check");
  assert.equal(r.blockReason({ status: 200, url, text: "Site Safety: unusual activity", hasContent: true }), "");
  assert.equal(r.blockReason({ status: 200, url, text: "0 notifications Home Jobs" }), "");
});

const node = (text, extra = {}) => ({ innerText: text, textContent: text, querySelector: () => null, querySelectorAll: () => [], getAttribute: () => null, ...extra });

test("cards give the id, title, company, place and date, once each", () => {
  const card = id => node("Safety Advisor Posted 2 days ago", {
    getAttribute: () => `job-card-component-ref-${id}`,
    querySelectorAll: () => [node("x", { querySelector: () => node("Safety Advisor ") }), node("Acme"), node("Perth, WA (On-site)"),
      node("108.8K AUD/yr - 119K AUD/yr"), node("Easy Apply")],
  });
  const doc = { querySelectorAll: () => [card("4507562742"), card("4507562742"), card("bad")],
    querySelector: () => node("", { getAttribute: () => "Location Western Australia, Australia" }) };
  assert.deepEqual(r.extractCards(doc), { where: "Western Australia, Australia", ads: [{ id: "4507562742", title: "Safety Advisor", company: "Acme",
    location: "Perth, WA (On-site)", listed: "2 days ago", salary: "108.8K AUD/yr - 119K AUD/yr", easy_apply: true }] });
});

// The company's own "About the company" text uses the same kind of box: it is never the ad.
const box = (heading, text) => ({ innerText: text, innerHTML: `<p>${text}</p>`,
  parentElement: { querySelector: () => null, parentElement: { querySelector: () => ({ textContent: heading }), parentElement: null } } });
const boxes = body => [box("About the company", "We are big"), ...(body === null ? [] : [box("About the job", body)])];

test("an ad page gives its text, its state and where the application happens", () => {
  const page = (text, label, body = "Duties") => ({
    body: { innerText: text },
    querySelectorAll: selector => (selector.includes("expandable") ? boxes(body) : label ? [node("", { getAttribute: () => label })] : []),
  });
  assert.deepEqual(r.extractDetail(page("Title About the job Duties", "Apply on company website")), { state: "open", adHtml: "<p>Duties</p>", route: "external" });
  assert.equal(r.extractDetail(page("Title About the job", "Easy Apply to Safety Advisor at Acme")).route, "quick");
  assert.equal(r.extractDetail(page("No longer accepting applications About the job")).state, "closed");
  assert.equal(r.extractDetail(page("About the job We are no longer accepting applications by post")).state, "open");
  assert.equal(r.extractDetail(page("Job id provided may not be valid", "", null)).state, "closed");
  assert.equal(r.extractDetail(page("loading", "", null)).state, "unknown");
  assert.equal(r.extractDetail(page("Title About the job", "Easy Apply", " ")).state, "unknown");      // container without its text yet
});
