// Minimal DOM adapter for the synthetic fixtures. No browser executable or network is needed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { createRequire } = require("node:module");
const { documentState, installGuard } = require("../apply/indeed");

function fixture(name) {
  const html = fs.readFileSync(path.join(__dirname, "fixtures/indeed", name + ".html"), "utf8");
  const elements = [...html.matchAll(/<(h[1-6]|button|legend)([^>]*)>([^<]+)<\/\1>/g)].map(([, tag, attrs, text]) => ({
    tag, innerText: text, type: attrs.match(/type="([^"]+)"/)?.[1], isConnected: true,
    getAttribute: () => null, getClientRects: () => [1],
    matches: selector => selector.split(",").includes(tag),
  }));
  const buttons = elements.filter(node => node.tag === "button" && node.innerText !== "Upload another PDF");
  return {
    buttons, title: "Synthetic Indeed form",
    body: { innerText: html.replace(/<[^>]+>/g, " ") },
    querySelectorAll: selector => selector.startsWith("h1") ? elements.filter(node => /^h[1-6]$/.test(node.tag))
      : selector.startsWith("button") ? buttons : [],
  };
}

const listeners = {};
global.window = { addEventListener: (name, callback) => { listeners[name] = callback; } };
global.getComputedStyle = () => ({ visibility: "visible" });
global.location = new URL("https://smartapply.indeed.com/beta/indeedapply/form/contact");
const options = { job: "local123", title: "Synthetic", fixture: true };
installGuard();

global.document = fixture("resume");
assert.equal(documentState(options).phase, "resume");
global.document.title = "Just a moment...";
assert.equal(documentState(options).phase, "challenge");
global.document = fixture("questions");
assert.equal(documentState(options).phase, "questions");
const next = document.buttons[0];
documentState({ ...options, operation: "continue", element: next });
assert.equal(eventBlocked("click", next), false);

// Simulate a SPA changing to review after the old Continue control was armed.
global.document = fixture("review");
assert.equal(documentState(options).phase, "review");
assert.equal(eventBlocked("click", next), true);
assert.equal(eventBlocked("submit", next), true);
for (const button of document.buttons) {
  assert.equal(eventBlocked("click", button), true);
  for (const operation of ["entry", "continue", "file", "field", "menu", "uploadMenu", "radio"]) {
    assert.throws(() => documentState({ ...options, operation, element: button }), /cannot be used/);
  }
}
documentState({ ...options, operation: "clearGuard" });
assert.equal(eventBlocked("click", document.buttons[1]), false); // The person can click at handoff.

function eventBlocked(name, node) {
  let blocked = false;
  listeners[name]({
    composedPath: () => [node],
    preventDefault: () => { blocked = true; },
    stopImmediatePropagation: () => {},
  });
  return blocked;
}

async function checkProtocol() {
  const source = path.join(__dirname, "../apply/harness_browser.js");
  const environment = { process, require: createRequire(source), module: { exports: {} } };
  vm.runInNewContext(fs.readFileSync(source, "utf8") + `
module.exports.dispatchAtReview = browserPage => {
  page = browserPage;
  indeedJob = { fixture: true, job: "local123", title: "Synthetic" };
  indeedUploaded = true;
  return dispatch;
};
`, environment);
  const dispatch = environment.module.exports.dispatchAtReview({
    url: () => location.href, evaluate: (fn, args) => fn(args), isClosed: () => false,
    locator() { throw new Error("unexpected access to a review control"); },
  });
  for (const button of document.buttons) {
    for (const command of ["click", "preflight", "submit", "choose", "upload", "fill", "check", "typeahead"]) {
      await assert.rejects(dispatch({ command, id: button.innerText, expected_url: location.href }), /review-only/);
    }
    for (const command of ["indeed_entry", "indeed_resume", "indeed_continue"]) {
      const result = await dispatch({ command, changes: [] });
      assert.equal(result.phase, "review");
    }
  }
}
checkProtocol().catch(error => { console.error(error); process.exitCode = 1; });
