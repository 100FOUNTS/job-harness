// Pure parts of apply/seek_read.js with a tiny fake DOM. No browser, no network.
const assert = require("node:assert/strict");
const test = require("node:test");
const { EMPTY_TEXT, safeHost, pageKind, jobUrl, blockReason, extractCards, extractDetail, classifyApply } = require("../apply/seek_read");

// A fake element: `auto` maps data-automation names to inner text; `link` is the first /job/ href.
function card(auto, link, bullets = [], innerText = "") {
  return {
    innerText,
    querySelector(selector) {
      const named = selector.match(/^\[data-automation="([^"]+)"\]$/);
      if (named) return auto[named[1]] === undefined ? null : { innerText: auto[named[1]] };
      if (selector === 'a[href*="/job/"]') return link ? { getAttribute: () => link } : null;
      return null;
    },
    querySelectorAll: selector => selector === "ul li" ? bullets.map(innerText => ({ innerText })) : [],
  };
}
const page = cards => ({ querySelectorAll: () => cards });

test("only SEEK results pages and ad pages are allowed", () => {
  assert.equal(pageKind("https://au.seek.com/gis-jobs/in-Western-Australia-WA?daterange=7&sortmode=ListedDate"), "results");
  assert.equal(pageKind("https://www.seek.com.au/water-engineer-jobs/in-All-Perth-WA"), "results");
  assert.equal(pageKind("https://au.seek.com/job/96564796"), "job");
  assert.equal(pageKind("https://www.seek.com.au/job/96564796/"), "job");
  for (const bad of [
    "http://au.seek.com/job/1", "https://seek.com.au/job/1", "https://au.seek.com.evil.test/job/1", "https://evil.test/job/1",
    "https://user:pw@au.seek.com/job/1", "https://au.seek.com:8443/job/1", "https://au.seek.com/job/1#x",
    "https://au.seek.com/job/abc", "https://au.seek.com/job/1/apply", "https://au.seek.com/oauth/login",
    "https://au.seek.com/graphql", "https://au.seek.com/api/jobsearch/v5/search", "https://au.seek.com/profile",
    "https://au.seek.com/gis-jobs/in-Perth/../../graphql", "javascript:alert(1)", "not a url", "",
  ]) assert.equal(pageKind(bad), null, bad);
  assert.equal(jobUrl("96564796"), "https://au.seek.com/job/96564796");
  assert.equal(jobUrl("1/../x"), null);
  assert.equal(jobUrl(undefined), null);
});

test("job cards: the fields, one row per ad, no id means no row", () => {
  const out = extractCards(page([
    card({ jobTitle: "GIS Specialist", jobCompany: "Acme", jobLocation: "Perth WA", jobListingDate: "2d ago",
           jobShortDescription: "Maps.", jobSalary: "$100k", jobClassification: "Science" }, "/job/96548814?type=standard", ["Mapping", "", "Remote"]),
    card({ jobTitle: "Duplicate" }, "/job/96548814"),
    card({ jobTitle: "No link" }, ""),
    card({ jobTitle: "Second" }, "/job/5", [], "Second\nThis is a part time job\nPerth"),
    card({ jobTitle: "Third" }, "/job/6", [], "Third\nThis is an Internship job"),
    card({ jobTitle: "Fourth" }, "/job/7", [], "Fourth\nThis is not what we are looking for."),
  ]));
  assert.equal(out.length, 4);
  assert.deepEqual(out.slice(1).map(x => x.work_type), ["Part time", "Internship", ""]);
  assert.deepEqual(out[0], {
    id: "96548814", title: "GIS Specialist", company: "Acme", location: "Perth WA", listed: "2d ago", teaser: "Maps.",
    salary: "$100k", classification: "Science", work_type: "", bullets: ["Mapping", "Remote"],
  });
  assert.equal(out[1].id, "5");
  assert.equal(extractCards(page([card({}, "/job/8", [], "A\nThis is a full time job")]))[0].work_type, "Full time");
});

test("block, challenge, CAPTCHA and login wall are recognised; ordinary pages are not", () => {
  const ok = { status: 200, url: "https://au.seek.com/gis-jobs", text: "5 jobs", hasContent: true, challenge: false };
  assert.equal(blockReason(ok), "");
  assert.equal(blockReason({ ...ok, status: 403 }), "HTTP 403");
  assert.equal(blockReason({ ...ok, status: 429 }), "HTTP 429");
  assert.equal(blockReason({ ...ok, hasContent: false, text: "Just a moment..." }), "Cloudflare block or challenge page");
  assert.equal(blockReason({ ...ok, hasContent: false, text: "Sorry, you have been blocked" }), "Cloudflare block or challenge page");
  assert.equal(blockReason({ ...ok, hasContent: false, text: "Please complete the CAPTCHA" }), "CAPTCHA or challenge");
  assert.equal(blockReason({ ...ok, hasContent: false, text: "", challenge: true }), "CAPTCHA or challenge");
  assert.equal(blockReason({ ...ok, url: "https://au.seek.com/oauth/login?returnUrl=%2Fjob%2F1", hasContent: false, text: "" }), "login wall");
  assert.equal(blockReason({ ...ok, hasContent: false, text: "Sign in to continue" }), "login wall");
  // An ad that happens to say "access denied" is still an ad.
  assert.equal(blockReason({ ...ok, text: "Our systems: access denied checks" }), "");
});

test("apply control: quick, external, unknown", () => {
  assert.equal(classifyApply({ text: "Quick apply", href: "/job/1/apply" }), "quick");
  assert.equal(classifyApply({ text: "Apply on employer site", href: "/job/1/apply" }), "external");
  assert.equal(classifyApply({ text: "Apply", href: "https://careers.example.test/job/1" }), "external");
  assert.equal(classifyApply({ text: "Apply", href: "/job/1/apply" }), null);
  assert.equal(classifyApply({ text: "Apply\u2060", href: "/job/1/apply", target: "_blank" }), "external");
  assert.equal(classifyApply({ text: "Quick apply\u2060", href: "/job/1/apply", target: "_blank" }), "quick");
  assert.equal(classifyApply({ text: "", href: "" }), null);
  assert.equal(classifyApply(null), null);
});

function adPage({ body, apply, text = "", expiredNode = false, title = "GIS Officer" } = {}) {
  const nodes = {
    '[data-automation="jobAdDetails"]': body === undefined ? null : { innerHTML: body },
    '[data-automation="job-detail-apply"]': apply ? { innerText: apply.text, getAttribute: n => apply[n] || "" } : null,
    '[data-automation="expiredJobPage"]': expiredNode ? {} : null,
    '[data-automation="job-detail-title"]': title ? { innerText: title } : null,
    '[data-automation="advertiser-name"]': { innerText: "Acme" },
  };
  return { body: { innerText: text }, querySelector: sel => nodes[sel] || null };
}

test("ad page: open, closed and unknown are told apart", () => {
  const open = extractDetail(adPage({ body: "<p>Hello</p>", apply: { text: "Quick apply", href: "/job/1/apply" } }));
  assert.equal(open.state, "open");
  assert.equal(open.adHtml, "<p>Hello</p>");
  assert.equal(open.title, "GIS Officer");
  assert.equal(open.company, "Acme");
  assert.equal(open.apply.text, "Quick apply");
  assert.equal(extractDetail(adPage({ text: "This job is no longer advertised" })).state, "closed");
  assert.equal(extractDetail(adPage({ expiredNode: true })).state, "closed");
  // Nothing recognisable on the page (layout change, partial load): unknown, never closed.
  assert.equal(extractDetail(adPage({ text: "Something else entirely" })).state, "unknown");
  assert.equal(extractDetail(adPage({})).adHtml, "");
});

test("extractors have no outside references (Playwright sends their source into the page)", () => {
  for (const fn of [extractCards, extractDetail]) {
    const source = fn.toString();
    for (const outside of ["CARD", "AD)", "classifyApply", "HOSTS", "pageKind"]) assert.ok(!source.includes(outside), `${fn.name} uses ${outside}`);
  }
});

test("a heading with 10 jobs is not an empty result, a real 0 jobs is", () => {
  assert.equal(EMPTY_TEXT.test("GIS jobs in Perth 10 jobs found"), false);
  assert.equal(EMPTY_TEXT.test("1,0 jobs"), false);
  assert.equal(EMPTY_TEXT.test("0 jobs found"), true);
  assert.equal(EMPTY_TEXT.test("Sorry, no matching jobs"), true);
});

test("a challenge page with a bare article is still a challenge", () => {
  const page = { status: 200, url: "https://au.seek.com/gis-jobs", text: "Please complete the captcha", hasContent: false, challenge: true };
  assert.equal(blockReason(page), "CAPTCHA or challenge");
});

test("safeHost reads the host and tolerates garbage", () => {
  assert.equal(safeHost("https://au.seek.com/job/1"), "au.seek.com");
  assert.equal(safeHost("not a url"), "");
});
