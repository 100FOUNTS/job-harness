// Private JSON-lines helper for scripts/browser.py. The public API never accepts selectors or code.
const readline = require("node:readline");
const { execFileSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs/promises");
const path = require("node:path");

const [, , profile, fixture] = process.argv;
const selector = [
  "input:not([type=hidden])", "textarea", "select", "button", "a[href]", "[role=button]",
  "[role=checkbox]", "[role=radio]", "[role=combobox]", "[role=option]", "[role=link]"
].join(",");
const textTypes = new Set(["text", "search", "email", "tel", "url", "number", "textarea"]);
const confirmation = /^(?:thank you for applying[.!]?|(?:your |the )?application (?:has been |was )?(?:sent|submitted)(?: successfully)?[.!]?|you(?:'ve| have) (?:successfully )?applied[.!]?)$/i;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const pace = () => wait(80 + Math.random() * 150);

let context, page, registry, folder, screenshotDir;
let shot = 0;
let generation = 0;

function permitted(url, write = false, linkedinKey = null) {
  if (fixture && url === fixture) return;
  const parsed = new URL(url);
  if (parsed.protocol !== "https:" || parsed.username || parsed.password) {
    throw new Error("Only HTTPS page URLs without credentials are allowed.");
  }
  if (write && /(^|\.)linkedin\.com\.?$/i.test(parsed.hostname)) {
    const job = parsed.pathname.match(/^\/jobs\/view\/(?:[\w-]+-)?([0-9]+)\/?$/);
    if (!job || !["www.linkedin.com", "linkedin.com"].includes(parsed.host) || linkedinKey !== "linkedin:" + job[1]) {
      throw new Error("Only tracked LinkedIn Easy Apply forms can be edited.");
    }
  }
}

async function start() {
  let chromium;
  try {
    ({ chromium } = require("playwright"));
  } catch (error) {
    if (error.code !== "MODULE_NOT_FOUND") throw error;
    throw new Error("Playwright is unavailable. Install the browser tools with job setup --apply-tools.");
  }
  context = await chromium.launchPersistentContext(profile, {
    ...(fixture ? { headless: true } : { channel: "chrome", headless: false }),
    viewport: { width: 1280, height: 900 },
    acceptDownloads: false,
    serviceWorkers: "block",
    timeout: 20000,
  });
  page = context.pages()[0] || await context.newPage();
  for (const other of context.pages()) if (other !== page) await other.close();
  context.on("page", other => { if (other !== page) other.close().catch(() => {}); });
  await page.route("**/*", route => {
    const request = route.request();
    if (request.isNavigationRequest()) {
      try { permitted(request.url()); } catch { return route.abort(); }
    }
    return route.continue();
  });
  // Install before site code. Block implicit native submits and recheck click targets at dispatch.
  await page.addInitScript(() => {
    window.addEventListener("click", event => {
      if (window.__jobHarnessBlocksClick?.(event)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    window.addEventListener("submit", event => {
      if (!window.__jobHarnessMaySubmit?.(event.submitter)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
  });
  page.on("framenavigated", frame => {
    if (frame !== page.mainFrame()) return;
    const previous = registry;
    registry = null;
    previous?.dispose().catch(() => {});
  });
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(12000);
}

async function elements() {
  if (!registry) {
    const handle = await page.evaluateHandle(({ selector, generation }) => {
      const ids = new WeakMap();
      const indexed = new Map();
      let next = 0;
      let submitter = null;
      Object.defineProperty(window, "__jobHarnessMaySubmit", {
        configurable: true, value: node => submitter !== null && node === submitter,
      });
      const clean = value => String(value ?? "").replace(/[\u200b-\u200f\u2060\ufeff]/g, "")
        .replace(/\s+/g, " ").trim().slice(0, 240);
      const visible = node => node.getClientRects().length > 0
        && getComputedStyle(node).visibility === "visible";
      function challenge() {
        const prompt = /captcha|anti[- ]?bot|bot (?:check|detection)|security (?:check|verification|challenge|prompt)|verify (?:your|you|that)|verification (?:code|required|prompt)|identity verification|two[- ](?:step|factor) verification|one.time (?:code|password)|please (?:sign in|log in)|prove you|are you (?:a )?(?:human|robot)|^(?:sign in|log in|login)(?: to .*)?$|inicia sesión|verifica tu identidad|código de verificación/im;
        return /\/(?:login|checkpoint|challenge|authwall)\b/i.test(location.pathname)
          || prompt.test(document.body.innerText)
          || Array.from(document.querySelectorAll('input[type=password],input[autocomplete=one-time-code],iframe,[id*="captcha" i], [class*="captcha" i]'))
            .some(item => visible(item) && (item.localName !== "iframe" || /captcha|challenge|verification|arkose|turnstile/i.test(item.src + item.title)));
      }
      function easyControl(node, sending) {
        const modal = node.closest('.jobs-easy-apply-modal,.jobs-easy-apply-content,[data-test-modal-id="easy-apply-modal"]');
        const name = label(node);
        if (sending) return !!modal && node.matches('button,input[type=submit]') &&
          /^(?:submit application|enviar solicitud)$/i.test(name);
        if (!modal) return node.matches("button") &&
          /^(?:easy apply|solicitud sencilla)(?: to .*)?$/i.test(clean(node.innerText) || name);
        if (node.matches("a")) return false;
        if (node.matches("button,[role=button],input[type=button]")) {
          return /^(?:next|continue|review(?: your application)?|back|edit|previous|siguiente|continuar|revisar|atrás|editar)$/i
            .test(clean(node.innerText) || name);
        }
        return !/\b(?:submit|send|finish|enviar|finalizar)\b/i.test(name);
      }
      const id = node => {
        if (!ids.has(node)) ids.set(node, `${generation}:${++next}`);
        indexed.set(ids.get(node), node);
        return ids.get(node);
      };
      const labelText = item => {
        const copy = item.cloneNode(true);
        copy.querySelectorAll("input,textarea,select,button").forEach(control => control.remove());
        return copy.textContent;
      };
      const label = node => clean(
        node.getAttribute("aria-labelledby")?.split(/\s+/).map(ref => document.getElementById(ref)?.innerText).join(" ")
        || node.getAttribute("aria-label") || Array.from(node.labels || [], labelText).join(" ")
        || node.innerText || (node.matches("input[type=button],input[type=submit],input[type=reset]") && node.value)
        || node.alt || node.title || node.placeholder || node.name || ""
      );
      function describe(node) {
        const tag = node.localName;
        const form = node.form || node.closest("form");
        const type = node.type || tag;
        const name = label(node);
        const role = node.getAttribute("role") || ({
          textarea: "textbox", select: node.multiple ? "listbox" : "combobox", button: "button", a: "link",
          input: ({ checkbox: "checkbox", radio: "radio", number: "spinbutton",
            button: "button", submit: "button", reset: "button", image: "button", file: "button" })[type] || "textbox"
        })[tag];
        const clickable = role === "button" || role === "link" || node.matches("button,a[href]");
        const lastStep = node.closest('[data-final-step="true"],[data-step="review"],[data-step="final"]')
          || (form && (/\/(?:review|final|confirm)\/?$/i.test(location.pathname)
          || Array.from(form.querySelectorAll("h1,h2,h3,legend")).some(item =>
            visible(item) && /^(?:final step|review(?: your)? application|confirm(?: your)? application)$/i.test(clean(item.innerText)))));
        const sends = /\b(?:submit|send|apply now|finish|confirm (?:your )?application)\b/i;
        const submit = (/(^|\.)linkedin\.com$/i.test(location.hostname) && easyControl(node, true))
          || /^(submit|image)$/.test(type) || Boolean(clickable &&
          (sends.test(name) || sends.test(clean(node.innerText)) || sends.test(clean(node.value))
            || /\/(?:submit|send|finish)(?:\b|$)/i.test(node.href || "")
            || (lastStep && !/^(?:back|previous|cancel|edit\b.*)$/i.test(name))));
        const radios = type === "radio" && node.name
          ? Array.from(document.querySelectorAll('input[type=radio]')).filter(
              item => item.name === node.name && item.form === node.form && visible(item))
          : type === "radio" ? [node] : [];
        const options = tag === "select"
          ? Array.from(node.options).slice(0, 60).map(item => ({
              label: clean(item.label), value: item.value, index: item.index, disabled: item.matches(":disabled")
            }))
          : radios.slice(0, 60).map(item => ({
              id: id(item), label: label(item), value: item.value, disabled: item.matches(":disabled")
            }));
        let value = null;
        if (type === "file") value = Array.from(node.files, file => file.name);
        else if (type === "password") value = null;
        else if (/^(checkbox|radio)$/.test(type)) value = node.checked;
        else if (tag === "select" && node.multiple) value = Array.from(node.selectedOptions, item => item.value);
        else if (!clickable && "value" in node) value = String(node.value).slice(0, 4000);
        return { id: id(node), role, label: name, type, tag, required: !!node.required ||
          node.getAttribute("aria-required") === "true", disabled: node.matches(":disabled") ||
          node.getAttribute("aria-disabled") === "true", value,
          form: form ? id(form) : null, options, submit, clickable };
      }
      Object.defineProperty(window, "__jobHarnessBlocksClick", {
        configurable: true, value: event => {
          const node = event.composedPath().find(item => item instanceof Element && item.matches(selector));
          if (!node) return false;
          if (/(^|\.)linkedin\.com$/i.test(location.hostname) &&
              (challenge() || !easyControl(node, node === submitter))) return true;
          return (describe(node).submit && node !== submitter) ||
            (node.localName === "a" && !/^https:/i.test(node.href) && node.href !== location.href);
        },
      });
      function visibleText(query) {
        return Array.from(document.querySelectorAll(query)).filter(visible)
          .map(node => clean(node.innerText || node.validationMessage)).filter(Boolean).slice(0, 40);
      }
      return {
        challenge, easyControl,
        snapshot: () => {
          for (const [key, node] of indexed) if (!node.isConnected) indexed.delete(key);
          const nodes = Array.from(document.querySelectorAll(selector)).filter(visible);
          if (/(^|\.)linkedin\.com$/i.test(location.hostname)) {
            const modal = document.querySelector('.jobs-easy-apply-modal,.jobs-easy-apply-content,[data-test-modal-id="easy-apply-modal"]');
            if (modal) nodes.sort((a, b) => Number(modal.contains(b)) - Number(modal.contains(a)));
          }
          return {
            url: location.href, elements: nodes.slice(0, 120).map(describe), truncated: nodes.length > 120,
            headings: visibleText("h1,h2,h3,h4,h5,h6,[role=heading]"),
            errors: visibleText('[role=alert],[aria-invalid=true],.error,[data-error]'),
          };
        },
        node: key => indexed.get(key),
        describe: node => node?.isConnected && node.matches(selector) && visible(node) ? describe(node) : null,
        allowSubmit: node => { submitter = node; },
      };
    }, { selector, generation: ++generation });
    registry = handle;
  }
  return registry;
}

async function target(id) {
  const state = await elements();
  const handle = await state.evaluateHandle((api, key) => api.node(key), id);
  const node = handle.asElement();
  if (!node) {
    await handle.dispose();
    throw new Error("Unknown or stale control ID. Take a new snapshot.");
  }
  return { state, node };
}

async function snap(label) {
  if (!folder || !page) return;
  try {
    screenshotDir ||= await fs.mkdtemp(path.join(folder, "browser_steps-"));
    await page.screenshot({ path: path.join(screenshotDir, `${++shot}_${label}.png`),
      fullPage: true, timeout: 2000 });
  } catch {
    // Screenshots are evidence and are best-effort.
  }
}

async function fill(node, control, value) {
  if (!textTypes.has(control.type)) throw new Error("Expected a text field.");
  if (value.length > 10000) throw new Error("Text exceeds 10,000 characters.");
  if (control.type === "textarea") {
    await node.evaluate((item, text) => {
      if (item.disabled || item.readOnly) throw new Error("Textarea is read-only.");
      item.focus();
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(item, text);
      item.dispatchEvent(new Event("input", { bubbles: true }));
      item.dispatchEvent(new Event("change", { bubbles: true }));
    }, value);
    return;
  }
  if (/[\r\n\t]/.test(value)) throw new Error("Use a single line for this field.");
  if (value.length > 400) throw new Error("Single-line text exceeds 400 characters.");
  await node.fill("");
  // A short random per-key delay reaches widgets that only respond to real keyboard events.
  await node.type(value, { delay: 12 + Math.floor(Math.random() * 18), timeout: 15000 });
}

async function choose(node, control, option) {
  if (control.tag !== "select" && control.type !== "radio") {
    throw new Error("Expected a select or radio control.");
  }
  const matches = control.options.filter(item => !item.disabled &&
    (item.id === option || item.value === option || item.label === option));
  if (matches.length !== 1) throw new Error("Choose one exact, unambiguous option from the snapshot.");
  if (control.tag === "select") {
    await node.selectOption({ index: matches[0].index });
  } else {
    const { node: radio } = await target(matches[0].id);
    try { await radio.check(); } finally { await radio.dispose(); }
  }
}

async function typeahead(node, control, value, current, linkedinKey) {
  await fill(node, control, value);
  if (!value.trim()) throw new Error("Enter text to search for a suggestion.");
  const bound = await node.evaluate(item => item.getAttribute("aria-controls") || item.getAttribute("aria-owns"));
  const lists = bound ? page.locator(`[id=${JSON.stringify(bound)}]:visible`) : page.locator('[role=listbox]:visible');
  const options = lists.locator('[role=option]:visible:not([aria-disabled=true])');
  await options.first().waitFor({ timeout: 4000 }).catch(error => {
    if (error.name !== "TimeoutError") throw error;
  });
  const labels = (await options.allTextContents()).map(text => text.trim());
  const needle = value.trim().toLowerCase();
  const exact = labels.filter(label => label.toLowerCase() === needle);
  const matches = exact.length ? exact : labels.filter(label => label.toLowerCase().startsWith(needle));
  if (matches.length !== 1) return { selected: null, candidates: labels.slice(0, 40) };
  permitted(page.url(), true, linkedinKey);
  if (page.url() !== current) throw new Error("The page changed. Take a new snapshot.");
  const option = lists.getByRole("option", { name: matches[0], exact: true });
  const candidate = await option.elementHandle();
  try {
    if (linkedinKey) await checkChallenge();
    const info = await (await elements()).evaluate((api, item) => api.describe(item), candidate);
    if (!info || info.submit) throw new Error("Suggestion looks like a submit control.");
    await candidate.click();
  } finally {
    await candidate.dispose();
  }
  return { selected: matches[0] };
}

async function hasConfirmation(linkedinKey) {
  const text = await page.locator("body").innerText({ timeout: 1500 });
  return text.split(/\n/).map(line => line.trim()).find(line => confirmation.test(line) ||
    (linkedinKey && /^(?:your application was sent to .+|application sent to .+|solicitud enviada(?: a .+)?)[.!]?$/i.test(line)));
}

// Last gate before a LinkedIn click, the same idea as apply_seek.js: the Python harness decides, right now, and spends
// the one-time permit (mode, go-live, consent, scheduled run, quota). A request that reaches this helper some other
// way, or a missing or failing verifier, never clicks. The interpreter must be the one that issued the permit (it is
// recorded in the permit, in the private folder), so a request cannot name a different "verifier".
function finalGate(verify, linkedinKey) {
  try {
    const { python, slug, key, permit, run } = verify || {};
    const hex = /^[a-f0-9]{64}$/;
    if (key !== linkedinKey || typeof slug !== "string" || !hex.test(permit || "") || !hex.test(run || "")) throw new Error("incomplete");
    if (typeof python !== "string" || !path.isAbsolute(python) || !/^python(?:w|3(?:\.\d+)?)?(?:\.exe)?$/i.test(path.basename(python))) {
      throw new Error("untrusted interpreter");
    }
    if (path.basename(profile) !== slug || path.basename(path.dirname(profile)) !== "browser") throw new Error("wrong profile");
    const digest = crypto.createHash("sha256").update(permit).digest("hex").slice(0, 16);
    const grant = JSON.parse(require("node:fs").readFileSync(path.resolve(profile, "../../permits", slug + "-" + digest + ".json"), "utf8"));
    if (grant.python !== python || grant.key !== key) throw new Error("wrong launcher");
    const root = path.resolve(__dirname, "..");
    const out = execFileSync(python, ["-E", path.join(root, "scripts/apply.py"), slug, "check", "--platform", "linkedin",
      "--key", key, "--permit=" + permit, "--consume"], {
      cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30000,
      env: { ...process.env, HARNESS_LINKEDIN_RUN: run },
    });
    const reply = JSON.parse(out.trim().split("\n").pop());
    return reply.ok === true ? { ok: true } : { ok: false, why: String(reply.why || "refused").slice(0, 300) };
  } catch {
    return { ok: false, why: "the harness check could not run" };
  }
}

async function send(node, linkedinKey, verify) {
  if (await hasConfirmation(linkedinKey)) throw new Error("A confirmation is already visible.");
  if (linkedinKey) {
    await checkChallenge();
    const gate = finalGate(verify, linkedinKey);
    if (!gate.ok) return { refused: true, why: gate.why };      // nothing was clicked
  }
  await node.click({ timeout: 5000 });
  for (let i = 0; i < 15; i++) {
    if (linkedinKey) {
      await checkChallenge();
      permitted(page.url(), true, linkedinKey);
    }
    const message = await hasConfirmation(linkedinKey);
    if (message) return { confirmed: true, url: page.url(), confirmation: message.slice(0, 240) };
    await wait(300);
  }
  return { confirmed: false, url: page.url() };
}

async function checkChallenge() {
  if (await (await elements()).evaluate(api => api.challenge())) {
    throw new Error("Login, CAPTCHA or verification detected. Stop and hand back to the person.");
  }
}

async function act({ command, id, expected_url, value, option, on, path: file, linkedin_key: linkedinKey, verify }) {
  permitted(page.url(), true, linkedinKey);
  if (page.url() !== expected_url) throw new Error("The page changed. Take a new snapshot.");
  if (linkedinKey) await checkChallenge();
  const { state, node } = await target(id);
  try {
    if (command !== "preflight") await pace();
    permitted(page.url(), true, linkedinKey);
    if (page.url() !== expected_url) throw new Error("The page changed. Take a new snapshot.");
    const control = await state.evaluate((api, item) => api.describe(item), node);
    if (!control || control.disabled) throw new Error("Control is unavailable. Take a new snapshot.");
    const sending = command === "submit" || command === "preflight";
    if (linkedinKey) {
      await checkChallenge();
      if (!await state.evaluate((api, { item, sending }) => api.easyControl(item, sending), { item: node, sending })) {
        throw new Error("Expected a LinkedIn Easy Apply control. Stop at review.");
      }
    }
    if (sending) {
      if (!control.submit) throw new Error("This control does not look like a submit control.");
      if (command === "preflight") {
        if (await hasConfirmation(linkedinKey)) throw new Error("A confirmation is already visible.");
        return { ok: true };
      }
      await state.evaluate((api, item) => api.allowSubmit(item), node);
      try { return await send(node, linkedinKey, verify); }
      finally { await state.evaluate(api => api.allowSubmit(null)).catch(() => {}); }
    }
    if (control.submit) throw new Error("Submit controls require browser_submit.");
    if (command === "click" && control.tag === "a") {
      permitted(await node.evaluate(item => item.href), true);
    }
    if (linkedinKey && command === "check" && on && /(?:headline|current employer|update my profile|titular|empleador actual)/i.test(control.label)) {
      throw new Error("Leave LinkedIn profile changes unticked.");
    }
    if (command === "fill") await fill(node, control, value);
    else if (command === "choose") await choose(node, control, option);
    else if (command === "typeahead") return await typeahead(node, control, value, expected_url, linkedinKey);
    else if (command === "check" && control.type === "checkbox") await node.setChecked(on);
    else if (command === "upload" && control.type === "file") await node.setInputFiles(file);
    else if (command === "click" && control.clickable) await node.click();
    else throw new Error("This action is unavailable for the selected control.");
    return { ok: true, url: page.url() };
  } finally {
    await node.dispose();
  }
}

async function dispatch(request) {
  const { command, url } = request;
  if (command === "close") {
    await context?.close();
    return { closed: true };
  }
  if (command === "open") {
    permitted(url);
    if (!context) await start();
    folder = request.folder;
    shot = 0;
    screenshotDir = null;
    await page.goto(url, { waitUntil: "domcontentloaded" });
    permitted(page.url());
    await snap(command);
    return { url: page.url() };
  }
  if (!page) throw new Error("Open a page first.");
  if (command === "location") return { url: page.url() };
  if (command === "snapshot") {
    permitted(page.url());
    return (await elements()).evaluate(api => api.snapshot());
  }
  try {
    return await act(request);
  } finally {
    if (command !== "preflight") await snap(command);
  }
}

(async () => {
  try {
    for await (const line of readline.createInterface({ input: process.stdin, crlfDelay: Infinity })) {
      let request;
      try {
        request = JSON.parse(line);
        const result = await dispatch(request);
        process.stdout.write(JSON.stringify({ result }) + "\n");
      } catch (error) {
        const message = String(error.message || error);
        const reason = message.includes("bootstrap_check_in") && message.includes("Permission denied")
          ? "Chromium could not start: macOS denied Mach port registration (bootstrap_check_in)."
          : message.slice(0, 500);
        process.stdout.write(JSON.stringify({ error: reason }) + "\n");
      }
      if (request?.command === "close") break;
    }
  } finally {
    await context?.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
