// Indeed document inspection and action allowlist. This function also runs inside Chrome.
function documentState({ operation, element, job, title, fixture }) {
  const clean = text => String(text ?? "").replace(/\s+/g, " ").trim();
  const visible = node => node.getClientRects().length && getComputedStyle(node).visibility === "visible";
  const nodes = selector => [...document.querySelectorAll(selector)].filter(visible);
  const label = node => clean(node?.getAttribute("aria-label") || node?.innerText || node?.value);
  const headings = nodes("h1,h2,h3,h4,h5,h6,[role=heading]").map(label);
  const controls = nodes("button,[role=button],input[type=submit],input[type=image],a[href]");
  const sends = node => [label(node), clean(node?.innerText), clean(node?.value)].some(
    text => /\b(?:submit|send|apply now|finish|confirm (?:your )?application)\b|^apply(?: for (?:this )?job| to .+)?$/i.test(text));
  const continuation = node => node?.matches("button,input[type=submit],input[type=button],[role=button]") &&
    /^(?:continue|next|review(?: your application)?)$/i.test(label(node)) && !sends(node);
  const reviewHeading = headings.some(text => /^(?:review|review (?:your )?application(?: for .+)?)$/i.test(text));
  const review = reviewHeading && controls.some(node => /^(?:submit|image)$/.test(node.type) || sends(node));
  const final = reviewHeading || /\/(?:review|final|submit)(?:[-/]|$)/i.test(location.pathname)
    || controls.some(node => !node.matches("a") && sends(node));
  const prompt = document.body.innerText.split("\n").some(line =>
    !/^\s*(?:this site is )?protected by recaptcha\b/i.test(line) &&
    /just a moment|additional verification required|verify (?:that )?you(?: are|'re) human|verify (?:your identity|your email)|verification code|(?:enter|check).{0,30}(?:email|security|one.time) code|two[- ](?:step|factor)|\bcaptcha\b|unusual traffic|security (?:check|verification)|access denied/i.test(line));
  const challenge = prompt || /just a moment|access denied/i.test(document.title) ||
    /(^|\.)(?:secure|auth)\.indeed\.com$/i.test(location.hostname) ||
    /\/(?:login|signin|sign-in|auth|verify|verification|challenge|checkpoint|captcha)(?:\/|$)/i.test(location.pathname) ||
    headings.some(text => /^(?:sign in|log in|create an account)(?:\b|$)/i.test(text)) ||
    nodes('input[type=password],input[autocomplete=one-time-code],input[name=code],iframe').some(node =>
      node.localName !== "iframe" || /captcha|challenge|turnstile|verification/i.test(node.src + node.title) &&
        (!/\/recaptcha\/(?:api2|enterprise)\/anchor\b/.test(node.src) || !/[?&]size=invisible(?:&|$)/.test(node.src)));
  const results = location.hostname === "au.indeed.com" && location.pathname === "/jobs" &&
    new URL(location.href).searchParams.getAll("vjk").join() === job;
  const form = fixture || location.hostname === "smartapply.indeed.com" &&
    /^\/beta\/indeedapply\/form\//.test(location.pathname);
  const same = (a, b) => clean(a).toLowerCase() === clean(b).toLowerCase();
  const resultTitle = nodes('[data-testid=vj-job-title]')[0];
  const header = nodes('[data-testid="ia-JobHeader-headerContainer"]')[0];
  const jobMatches = fixture || (results ? same(resultTitle?.innerText, title) : header &&
    (header.innerText.split("\n").some(line => same(line, title)) || same(header.innerText, title)));
  const anchor = node => {
    if (!node?.matches('a[target=_blank]') || !node.closest('[data-testid=primary-apply-action]') ||
        !same(label(node), "Apply with Indeed")) return false;
    const url = new URL(node.href);
    return url.origin === "https://smartapply.indeed.com" && !url.username && !url.password &&
      url.pathname === "/beta/indeedapply/applybyapplyablejobid";
  };
  const resume = headings.some(text => same(text, "Add a resume")) &&
    (fixture || location.pathname.includes("/resume-selection"));
  const editable = form && jobMatches && !challenge && !final;
  const cta = nodes('[data-testid=primary-apply-action] a,[data-testid=primary-apply-action] button');
  if (!operation) {
    if (fixture) window.__indeedFixture = true;
    if (challenge) return { phase: "challenge" };
    if (!jobMatches) return { phase: "unrecognised" };
    if (results) return { phase: cta.some(anchor) ? "entry" : cta.some(node =>
      /^apply on (?:the )?(?:company|employer)(?:'s)? (?:site|website)$/i.test(label(node))) ? "external" : "unrecognised" };
    if (!form) return { phase: "unrecognised" };
    if (review) return { phase: "review" };
    if (final) return { phase: "unrecognised" };
    const next = controls.filter(continuation);
    return { phase: resume ? "resume" : next.length === 1 && headings.length ? "questions" : "unrecognised",
      headings, hasNext: next.length === 1 };
  }

  const fileRadio = '[data-testid=resume-selection-file-resume-radio-card-input]';
  if (operation === "resumeSelected") {
    const filename = document.querySelector('[data-testid=resume-selection-file-resume-radio-card-label]');
    return editable && resume && document.querySelector(fileRadio)?.checked && same(filename?.innerText, element);
  }
  if (operation === "clearGuard") {
    window.__indeedAction = null;
    return;
  }
  // Only this click target is allowed, with its current label and phase rechecked at dispatch.
  function allowed(node) {
    const current = documentState({ job, title, fixture });
    if (operation === "entry") return current.phase === "entry" && anchor(node);
    if (!["resume", "questions"].includes(current.phase)) return false;
    if (operation === "continue") return current.hasNext && continuation(node);
    if (operation === "field") return current.phase === "questions" && node.matches("input,textarea,select") && !sends(node);
    if (current.phase !== "resume" || sends(node)) return false;
    if (operation === "menu") return node.matches('[data-testid=ResumeOptionsMenu]');
    if (operation === "uploadMenu") return node.matches('[data-testid=ResumeOptionsMenu-upload]');
    if (operation === "radio") return node.matches(fileRadio);
    if (operation === "file") return node.matches('input[type=file][data-testid=resume-selection-file-resume-radio-card-file-input]');
    return false;
  }
  if (!element?.isConnected || !allowed(element)) throw new Error("Indeed control changed or cannot be used. Review in Chrome.");
  window.__indeedAction = { element, allowed, navigation: operation === "continue" };
}

// Install before site code. Outside automated actions the person can use Chrome normally.
function installGuard() {
  window.addEventListener("click", event => {
    const action = window.__indeedAction;
    if (action && (!event.composedPath().includes(action.element) || !action.allowed(action.element))) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  window.addEventListener("submit", event => {
    const action = window.__indeedAction;
    if (!action) return;
    event.preventDefault();  // The site can handle intermediate steps in its SPA. Block native form posts.
    if (!action.navigation || event.submitter !== action.element || !action.allowed(action.element)) {
      event.stopImmediatePropagation();
    }
  }, true);
}

module.exports = { documentState, installGuard };
