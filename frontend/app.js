/* Faster Master single-page app (no build step). All data comes from the backend API. */
"use strict";

const $app = document.getElementById("app");
const state = { user: null, profile: null, summary: null };

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const h = (strings, ...vals) => strings.reduce((out, s, i) => out + s + (i < vals.length ? vals[i] : ""), "");
const unknown = (label = "not recorded") => `<span class="unknown">${label}</span>`;
const fmtMoney = (amt, cur) => (amt === null || amt === undefined ? unknown("tuition not recorded") : `${esc(amt)} ${cur ? esc(cur) : unknown("currency not recorded")}`);
const fmtDate = (d) => (d ? esc(d) : unknown("no deadline recorded"));
const COUNTRY = { DE: "Germany", GB: "United Kingdom", US: "United States" };

function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), 3500);
}

class ApiError extends Error {
  constructor(status, err) { super(err?.message || `Request failed (${status})`); this.status = status; this.code = err?.code; this.details = err?.details; }
}

async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method, credentials: "same-origin",
    headers: { "Content-Type": "application/json", "x-studyqa-request": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/api/auth/")) { state.user = null; location.hash = "#/login"; }
    throw new ApiError(res.status, data?.error);
  }
  return data;
}

function errorText(e) {
  const fieldErrs = e?.details?.errors?.map((x) => `${x.field}: ${x.message}`).join("; ");
  return esc(e?.message || "Something went wrong") + (fieldErrs ? ` (${esc(fieldErrs)})` : "");
}

/* Minimal safe markdown: escape first, then bold, lists, paragraphs, links. */
function md(text) {
  const lines = esc(text).split(/\r?\n/);
  let html = "", list = null;
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/(https?:\/\/[^\s<)]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
  for (const raw of lines) {
    const line = raw.trim();
    const ul = line.match(/^[-*•]\s+(.*)/), ol = line.match(/^\d+[.)]\s+(.*)/);
    if (ul || ol) {
      const tag = ul ? "ul" : "ol";
      if (list !== tag) { if (list) html += `</${list}>`; html += `<${tag}>`; list = tag; }
      html += `<li dir="auto">${inline((ul || ol)[1])}</li>`;
      continue;
    }
    if (list) { html += `</${list}>`; list = null; }
    if (!line) continue;
    const hd = line.match(/^#{1,4}\s+(.*)/);
    html += hd ? `<p dir="auto"><strong>${inline(hd[1])}</strong></p>` : `<p dir="auto">${inline(line)}</p>`;
  }
  if (list) html += `</${list}>`;
  return html;
}

function formErrors(form, e) {
  form.querySelectorAll(".field-error").forEach((x) => x.remove());
  const box = form.querySelector(".form-error");
  const fieldMap = {};
  (e?.details?.errors || []).forEach((x) => (fieldMap[x.field] = x.message));
  if (e?.details?.field) fieldMap[e.details.field] = e.message;
  (e?.invalid || []).forEach((x) => (fieldMap[x.field] = x.reason));
  let placed = 0;
  for (const [f, m] of Object.entries(fieldMap)) {
    const input = form.querySelector(`[name="${f}"]`);
    if (input) { input.insertAdjacentHTML("afterend", `<div class="field-error">${esc(m)}</div>`); placed++; }
  }
  if (box) { box.innerHTML = e?.message && !placed ? esc(e.message) : placed ? "Please fix the highlighted fields." : ""; box.hidden = !box.innerHTML; }
}

function formValues(form) {
  const out = {};
  new FormData(form).forEach((v, k) => { v = String(v).trim(); if (v !== "") out[k] = v; });
  return out;
}

// ------------------------------------------------------------------ routing
const routes = {
  "": landing, "login": loginPage, "register": registerPage, "onboarding": onboardingPage, "dashboard": dashboard,
  "chat": chatPage, "programs": programsPage, "program": programPage, "compare": comparePage,
  "scholarships": scholarshipsPage, "oversight": oversightPage,
  "applications": applicationsPage, "documents": documentsPage, "profile": profilePage,
};
const PUBLIC = new Set(["", "login", "register"]);

async function router() {
  const [name, ...rest] = location.hash.replace(/^#\/?/, "").split("/");
  if (state.user === null) {
    try { state.user = (await api("/api/auth/me")).user; } catch { state.user = false; }
  }
  if (!state.user && !PUBLIC.has(name)) { location.hash = "#/login"; return; }
  if (state.user && PUBLIC.has(name)) { location.hash = state.user.onboarding_completed ? "#/dashboard" : "#/onboarding"; return; }
  document.getElementById("topbar").hidden = !state.user;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.getAttribute("href") === `#/${name}`));
  const page = routes[name] || dashboard;
  window.scrollTo(0, 0);
  try { await page(...rest); } catch (e) { $app.innerHTML = `<div class="card form-error">${errorText(e)}</div>`; }
}
window.addEventListener("hashchange", router);
document.getElementById("logout").addEventListener("click", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* already logged out */ }
  state.user = false; state.profile = null; location.hash = "#/";
});

// ------------------------------------------------------------------ public pages
function landing() {
  $app.innerHTML = h`
  <section class="hero">
    <div>
      <div class="landing-brand"><img src="/static/logo.svg" alt="">Faster Master</div><h1>Find your Master's program with an AI admission assistant</h1>
      <p class="lead">Faster Master searches real programs in Germany, the UK and the US, checks your eligibility against
        stated requirements, compares universities and keeps track of your applications — in English or Arabic.</p>
      <div class="row"><a class="btn" href="#/register">Create account</a><a class="btn light" href="#/login">Log in</a></div>
    </div>
    <div class="hero-panel" aria-hidden="true">
      <div class="bubble me" dir="auto">عايز ماجستير علوم حاسب في ألمانيا</div>
      <div class="bubble">I found Computer Science Master's programs in Germany. Tuition, language and estimated deadlines are listed for each…</div>
      <div class="bubble me">Am I eligible for the first one?</div>
      <div class="bubble">IELTS 7.0 meets the stated minimum of 6.5. Your degree field needs a quick review…</div>
    </div>
  </section>
  <section class="grid three features">
    <div class="card feature"><span class="chip">Search</span><h3>Real program data</h3><p class="muted">Results come from our database. Missing values are shown as missing, never guessed.</p></div>
    <div class="card feature"><span class="chip">Eligibility</span><h3>Criterion by criterion</h3><p class="muted">See which requirements you meet and which need a human check.</p></div>
    <div class="card feature"><span class="chip">Your profile</span><h3>Tell it once</h3><p class="muted">Partial profiles are fine. Mention your GPA in chat and it is saved for next time.</p></div>
  </section>`;
}

function loginPage() {
  $app.innerHTML = h`
  <div class="card form-narrow">
    <h2>Log in</h2>
    <form id="f" novalidate>
      <div class="form-error" hidden></div>
      <label for="email">Email</label><input id="email" name="email" type="email" autocomplete="email" required>
      <label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required>
      <div class="row" style="margin-top:18px"><button class="btn" type="submit">Log in</button>
        <span class="muted small">No account? <a href="#/register">Register</a></span></div>
    </form>
  </div>`;
  const f = document.getElementById("f");
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const v = formValues(f);
    if (!v.email || !v.password) return formErrors(f, { message: "Enter your email and password." });
    f.querySelector("button").disabled = true;
    try {
      state.user = (await api("/api/auth/login", { method: "POST", body: { email: v.email, password: f.password.value } })).user;
      location.hash = state.user.onboarding_completed ? "#/dashboard" : "#/onboarding";
    } catch (e) { formErrors(f, e); } finally { f.querySelector("button").disabled = false; }
  });
}

function registerPage() {
  $app.innerHTML = h`
  <div class="card form-narrow">
    <h2>Create your Faster Master account</h2>
    <form id="f" novalidate>
      <div class="form-error" hidden></div>
      <label for="full_name">Full name</label><input id="full_name" name="full_name" autocomplete="name" required>
      <label for="email">Email</label><input id="email" name="email" type="email" autocomplete="email" required>
      <label for="password">Password <span class="opt">(8+ characters, letters and numbers)</span></label>
      <input id="password" name="password" type="password" autocomplete="new-password" required>
      <label for="password_confirm">Confirm password</label><input id="password_confirm" name="password_confirm" type="password" autocomplete="new-password" required>
      <div class="row" style="margin-top:18px"><button class="btn" type="submit">Create account</button>
        <span class="muted small">Have an account? <a href="#/login">Log in</a></span></div>
    </form>
  </div>`;
  const f = document.getElementById("f");
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = { full_name: f.full_name.value.trim(), email: f.email.value.trim(), password: f.password.value, password_confirm: f.password_confirm.value };
    const errs = [];
    if (body.full_name.length < 2) errs.push({ field: "full_name", message: "Enter your full name." });
    if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(body.email)) errs.push({ field: "email", message: "Enter a valid email." });
    if (body.password.length < 8) errs.push({ field: "password", message: "At least 8 characters." });
    if (body.password !== body.password_confirm) errs.push({ field: "password_confirm", message: "Passwords do not match." });
    if (errs.length) return formErrors(f, { details: { errors: errs } });
    f.querySelector("button").disabled = true;
    try { state.user = (await api("/api/auth/register", { method: "POST", body })).user; location.hash = "#/onboarding"; }
    catch (e) { formErrors(f, e); } finally { f.querySelector("button").disabled = false; }
  });
}

// ------------------------------------------------------------------ onboarding
const ACADEMIC = [
  ["age", "Age", "number", "e.g. 23"], ["gpa", "GPA", "number", "e.g. 3.4"], ["gpa_scale", "GPA scale (maximum)", "number", "e.g. 4"],
  ["bachelor_field", "Academic field / major", "text", "e.g. Computer Science"], ["university_name", "Current or previous university", "text", "e.g. Cairo University"],
  ["bachelor_degree", "Degree title", "text", "e.g. BSc Computer Engineering"], ["graduation_year", "Graduation year", "number", "e.g. 2024"],
  ["ielts_score", "IELTS score", "number", "0–9"], ["ielts_lowest", "Lowest IELTS part score", "number", "e.g. 6"], ["toefl_score", "TOEFL iBT score", "number", "0–120"],
];

function onboardingPage() {
  $app.innerHTML = h`
  <div class="card" style="max-width:820px;margin:0 auto">
    <h2>Welcome, ${esc(state.user.name.split(" ")[0])}! Tell us about your studies</h2>
    <p class="muted">Every field below is optional. Fill in what you know — you can skip now and tell the assistant later in chat.</p>
    <form id="f" novalidate>
      <div class="form-error" hidden></div>
      <div class="fields">${ACADEMIC.map(([n, l, t, p]) => `<div><label for="${n}">${l} <span class="opt">(optional)</span></label>
        <input id="${n}" name="${n}" type="${t === "number" ? "text" : t}" inputmode="${t === "number" ? "decimal" : "text"}" placeholder="${p}"></div>`).join("")}</div>
      <div class="row" style="margin-top:20px">
        <button class="btn" type="submit">Save and continue</button>
        <button class="btn light" type="button" id="skip">Skip for now</button>
      </div>
    </form>
  </div>`;
  const f = document.getElementById("f");
  const send = async (values) => {
    const r = await api("/api/onboarding", { method: "POST", body: { values } });
    if (!r.saved) return formErrors(f, { invalid: r.invalid_fields });
    state.user.onboarding_completed = true; location.hash = "#/dashboard";
  };
  f.addEventListener("submit", async (ev) => { ev.preventDefault(); try { await send(formValues(f)); } catch (e) { formErrors(f, e); } });
  document.getElementById("skip").addEventListener("click", async () => { try { await send({}); } catch (e) { formErrors(f, e); } });
}

// ------------------------------------------------------------------ dashboard
async function dashboard() {
  const [p, c] = await Promise.all([api("/api/profile"), api("/api/conversations")]);
  state.profile = p.profile; state.summary = p.summary;
  const k = p.summary.known;
  const facts = [["Field", k.bachelor_field], ["University", k.university_name],
    ["GPA", k.gpa !== undefined ? `${k.gpa}${k.gpa_scale ? " / " + k.gpa_scale : " (scale unknown)"}` : null],
    ["English", k.ielts_score ? `IELTS ${k.ielts_score}` : k.toefl_score ? `TOEFL ${k.toefl_score}` : null],
    ["Countries", p.summary.unrestricted.includes("country") ? "Any country" : (k.preferred_countries || []).map((x) => COUNTRY[x] || x).join(", ")],
    ["Budget", p.summary.unrestricted.includes("budget") ? "Any budget" : k.max_budget ? `${k.max_budget} ${k.preferred_currency || ""}` : null]];
  $app.innerHTML = h`
  <div class="row spread"><div><h1>Welcome back, ${esc(state.user.name.split(" ")[0])}</h1>
    <p class="muted">Your admission assistant remembers your profile and previous conversations.</p></div>
    <a class="btn" href="#/chat/new">Ask the assistant</a></div>
  <div class="grid two" style="margin-top:12px">
    <div class="card"><div class="row spread"><h2>Your profile</h2><a href="#/profile" class="btn light small">Edit</a></div>
      <div class="muted small">Academic profile ${p.summary.academic_completeness}% complete — optional, but it improves eligibility checks.</div>
      <div class="progress"><span style="width:${p.summary.academic_completeness}%"></span></div>
      <ul class="list">${facts.map(([l, v]) => `<li class="row spread"><span class="muted">${l}</span><span>${v ? esc(v) : unknown("not provided")}</span></li>`).join("")}</ul>
    </div>
    <div class="card"><div class="row spread"><h2>Recent conversations</h2><a class="btn light small" href="#/chat/new">New</a></div>
      ${c.conversations.length ? `<ul class="list">${c.conversations.slice(0, 6).map((x) => `<li><a href="#/chat/${x.conversation_id}"><strong dir="auto">${esc(x.title)}</strong></a>
        <div class="muted small" dir="auto">${esc(x.last_message || "")}</div></li>`).join("")}</ul>` : `<div class="empty">No conversations yet. Ask about programs, eligibility or deadlines.</div>`}
    </div>
  </div>
  <div class="grid three" style="margin-top:18px">
    <a class="card" href="#/programs" style="text-decoration:none"><h3>Explore programs</h3><p class="muted">Filter real programs by country, field, language and tuition.</p></a>
    <a class="card" href="#/compare" style="text-decoration:none"><h3>Compare programs</h3><p class="muted">Side by side, with advantages and missing data marked.</p></a>
    <a class="card" href="#/applications" style="text-decoration:none"><h3>Track applications</h3><p class="muted">Statuses, documents and verified vs estimated deadlines.</p></a>
  </div>`;
}

// ------------------------------------------------------------------ program rendering (shared)
function programFieldHtml(p) {
  const source = p.field_source;
  const links = (source?.sources || []).map((item) => {
    try {
      const url = new URL(item.url);
      if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return "";
      return `<a href="${esc(url.href)}" target="_blank" rel="noopener">${esc(item.title || "Source")}</a>`;
    } catch { return ""; }
  }).filter(Boolean);
  return `<h3>Field of study</h3><p dir="auto">${p.field ? esc(p.field) : unknown()}</p>` +
    (links.length ? `<p class="small muted">${links.join(" · ")} · Checked ${esc(source.source_checked_at)}. ` +
      `Source identified as official and relevant by a local operator; operator identity and source authority are not independently verified.</p>` : "");
}

function enrichmentProvenanceHtml(p) {
  const entries = p.enrichment_provenance || [];
  if (!entries.length) return '';
  return `<h3>Database enrichment sources</h3>${entries.map(entry => `<p class="small muted">${esc(entry.field.replaceAll('_', ' '))}: automatically extracted, awaiting review. ${entry.sources.map(source => {
    try {
      const url = new URL(source.url);
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return '';
      return `<a href="${esc(url.href)}" target="_blank" rel="noopener">${esc(source.title || 'Official source')}</a> · ${esc(source.retrieved_at)}`;
    } catch { return ''; }
  }).join(' · ')}</p>`).join('')}`;
}

function researchObservationsHtml(p) {
  const items = p.research_observations || [];
  if (!items.length) return '';
  const names = {program: 'Teaching language options', study_options: 'Study options', financial: 'Fees', deadlines: 'Deadlines', academic: 'Academic requirements',
    language: 'Language requirements', professional: 'Professional requirements', documents: 'Documents', application: 'Application process'};
  const value = (v) => typeof v === 'string' ? v : JSON.stringify(v);
  const source = (e) => {
    let link = '';
    try {
      const url = new URL(e.url);
      if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password)
        link = `<a href="${esc(url.href)}" target="_blank" rel="noopener">${esc(e.title || 'Source')}</a>`;
    } catch { /* leave evidence without a link */ }
    return `<div class="small muted">${link || 'Source unavailable'} · ${esc(e.source_completeness || 'unknown completeness')}` +
      `${e.headings?.length ? `<div>${esc(e.headings.join(' / '))}</div>` : ''}${e.excerpt ? `<blockquote dir="auto">${esc(e.excerpt)}</blockquote>` : ''}</div>`;
  };
  return `<h3>Researched information</h3>${items.map((obs) => {
    const sections = Object.keys(names).map((section) => {
      const records = obs.records.filter((r) => r.section === section);
      return `<h4>${esc(names[section])}</h4>` + (records.length ? records.map((r) => `<div class="card">` +
        Object.entries(r.fields).map(([key, f]) => `<p><strong>${esc(key.replaceAll('_', ' '))}</strong>: ` +
          `${f.value === null ? unknown('unresolved') : esc(value(f.value))} <span class="chip warn">${esc(f.status)}</span>` +
          `${f.reason ? `<br><span class="small muted">${esc(f.reason)}</span>` : ''}</p>` +
          f.candidates.map((c) => `<details><summary class="small">Candidate: ${esc(value(c.value))}${c.rejected_reason ? ' (rejected)' : ''}</summary>` +
            c.evidence.map(source).join('') + `</details>`).join('')).join('') + `</div>`).join('')
        : `<p class="small muted">No extracted record; information is unknown.</p>`);
    }).join('');
    const reviews = obs.field_reviews.length ? `<p class="small">Local field decisions: ` +
      obs.field_reviews.map((r) => `${esc(r.field_path)}: ${esc(r.decision)} (${esc(r.review_type.replaceAll('_', ' '))}${r.source_checked_at ? `, checked ${esc(r.source_checked_at)}` : ''}${r.review_type === 'local_attestation' ? `, official/relevant asserted: ${r.official_and_relevant_asserted === true ? 'yes' : 'no'}, unconditional asserted: ${r.unconditional_asserted === true ? 'yes' : 'no'}` : ''})`).join('; ') + `.</p>` : '';
    return `<details class="card"><summary>Automatically researched — not independently verified · ${esc(obs.extracted_at)}</summary>` +
      `<p class="small muted">Research: ${esc(obs.research_status)}; extraction: ${esc(obs.extraction_status)}. ` +
      `Source authority and local reviewer identity are not independently authenticated. A field decision does not review the whole record.</p>` +
      `${reviews}${sections}</details>`;
  }).join('')}`;
}

function programCard(p, { actions = true } = {}) {
  const u = p.university || {};
  return h`<div class="pcard">
    ${p.availability_status === 'closure_announced' ? '<p class="small muted">Official closure notice · verify availability</p>' : ''}
    <h4 dir="auto">${esc(p.name)}</h4>
    ${p.current_name ? `<div class="small">Now called: ${esc(p.current_name)}</div>` : ""}
    <div class="uni">${esc(u.name || "")}${u.country ? " · " + esc(COUNTRY[u.country] || u.country) : ""}</div>
    <dl>
      <dt>Program ID</dt><dd>${p.program_id == null ? unknown() : esc(p.program_id)}</dd>
      <dt>Tuition</dt><dd>${p.tuition_text ? esc(p.tuition_text) : fmtMoney(p.tuition_amount, p.tuition_currency)} ${trustChip(feeTrust(p))}</dd>
      <dt>Language</dt><dd>${p.languages?.length ? esc(p.languages.join(", ").toUpperCase()) : unknown()}</dd>
      <dt>Degree</dt><dd>${p.degree_level ? esc(p.degree_level) : unknown()}</dd>
      <dt>Duration</dt><dd>${p.duration_months ? `${p.duration_months} months` : unknown()}</dd>
      <dt>Deadline</dt><dd>${fmtDate(p.application_deadline)}${p.application_deadline ? " " + trustChip(deadlineTrust(p)) : ""}</dd>
    </dl>
    ${actions ? `<div class="actions"><a class="btn light small" href="#/program/${p.program_id}">Details</a>
      <button class="btn light small" data-compare="${p.program_id}">+ Compare</button></div>` : ""}
  </div>`;
}

// ------------------------------------------------------------------ how sure a fact is
/* Five words and a reason, never a percentage: we know where a fact comes from and how old it is, not how likely it is. */
const TRUST = { verified: ["ok", "Verified"], outdated: ["bad", "Outdated"], estimated: ["warn", "Estimate"], incomplete: ["warn", "Incomplete"], unknown: ["", "Unknown"] };
const CHECK_AGE_DAYS = 180;
const trustChip = ([level, why]) => `<span class="chip ${TRUST[level][0]}" title="${esc(why)}">${TRUST[level][1]}</span>`;
const tooOld = (day, today) => Boolean(day) && (today - new Date(day)) / 864e5 > CHECK_AGE_DAYS;

function feeTrust(p, today = new Date()) {
  const costs = p.costs || [], fees = costs.filter((c) => c.status === "fee" || c.status === "no_tuition");
  if (!fees.length) {
    return p.tuition_amount !== null && p.tuition_amount !== undefined ? ["estimated", "From an older catalogue, not checked on the official page."]
      : ["unknown", costs[0]?.text || "We have no fee from an official page. This does not mean that the program is free."];
  }
  const day = fees.map((c) => c.checked_on).sort()[0], thisYear = today.getFullYear() - (today.getMonth() < 7 ? 1 : 0);
  if (tooOld(day, today)) return ["outdated", `Last checked on the official page on ${day}.`];
  if (fees.some((c) => /^20\d\d\/\d\d$/.test(c.academic_year || "") && Number(c.academic_year.slice(0, 4)) < thisYear)) return ["outdated", "The official page gives the fee of a past academic year."];
  if (fees.length < costs.length) return ["incomplete", "We have the official fee for some groups of students only."];
  return ["verified", `Read on the official page on ${day}.${fees.some((c) => c.status === "fee" && !c.academic_year) ? " The page does not name the academic year." : ""}`];
}

function deadlineTrust(p, today = new Date()) {
  const official = p.deadline_status ? p.deadline_status === "official" : Boolean(p.requirements_status);
  if (p.application_deadline && official) return ["verified", "Next date on the official page."];
  if (p.application_deadline) return new Date(p.application_deadline) < today ? ["outdated", "This date from an older catalogue has passed."] : ["estimated", "From an older catalogue. Confirm it on the official page."];
  if ((p.official_deadlines || []).length) return ["outdated", "All official dates that we know have passed. The next ones are not published yet or not recorded."];
  return ["unknown", "We have no date from an official page."];
}

function trustRows(p, today = new Date()) {
  const r = p.review, rules = (p.admission_requirements || []).length, old = "From an older catalogue, not checked on the official page.";
  const program = !r ? ["estimated", old] : r.status === "active" ? (tooOld(r.checked_on, today) ? ["outdated", `Last found on the official website on ${r.checked_on}.`] : ["verified", `Found on the official website on ${r.checked_on}.`])
    : r.status === "closed" ? ["outdated", r.status_text] : ["unknown", r.status_text];
  const requirements = !r ? (p.requirements_text ? ["estimated", old] : ["unknown", "No requirements recorded."])
    : r.requirements_status === "verified" ? ["verified", "The complete list on the official page."] : rules ? ["incomplete", r.requirements_text] : ["unknown", r.requirements_text];
  return [["Program", program], ["Tuition", feeTrust(p, today)], ["Deadline", deadlineTrust(p, today)], ["Admission requirements", requirements],
    ["Language and duration", (p.languages || []).length || p.duration_months ? ["estimated", old] : ["unknown", "Not recorded."]]];
}

function trustHtml(p) {
  return `<section id="trust" class="card section"><h3 style="margin-top:0">How sure is this information?</h3>
    ${trustRows(p).map(([name, t]) => `<div class="crit">${trustChip(t)}<div><strong>${name}</strong><div class="small">${esc(t[1] || "")}</div></div></div>`).join("")}
    <p class="small muted">"Verified" means that the text of the official page supports the value. It was read by our software and not checked by the university.</p></section>`;
}

function compareList() { try { return JSON.parse(sessionStorage.getItem("compare") || "[]"); } catch { return []; } }
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-compare]");
  if (!b) return;
  const id = Number(b.dataset.compare), list = compareList();
  if (!list.includes(id)) list.push(id);
  sessionStorage.setItem("compare", JSON.stringify(list.slice(-10)));
  toast(`Added to comparison (${list.length} selected)`);
});

function eligibilityHtml(d) {
  const cls = { met: "ok", not_met: "bad", needs_review: "warn", not_specified: "" };
  const overall = { eligible: "ok", not_eligible: "bad", needs_review: "warn" }[d.overall];
  return h`<div><span class="chip ${overall}">Overall: ${esc(d.overall.replace("_", " "))}</span>
    ${d.criteria.map((c) => `<div class="crit"><span class="chip ${cls[c.status]}">${esc(c.status.replace("_", " "))}</span>
      <div><strong>${esc(c.criterion.replace(/_/g, " "))}</strong><div class="small">${esc(c.explanation)}</div>
      ${c.requirement ? `<div class="small muted" dir="auto">Requirement: ${esc(c.requirement)}</div>` : ""}</div></div>`).join("")}
    ${d.caveats?.length ? `<p class="small muted">${d.caveats.map(esc).join(" ")}</p>` : ""}</div>`;
}

const STATE_CHIP = {
  deadline_ahead: ["ok", "Deadline ahead"], rolling: ["ok", "No fixed deadline"], not_open_yet: ["warn", "Not open yet"],
  check_source: ["warn", "Dates not recorded"], closed: ["bad", "Cycle closed"],
};
const VERDICT_CHIP = {
  listed_conditions_met: ["ok", "You meet the listed conditions"], check_needed: ["warn", "Some conditions need your check"],
  not_eligible: ["bad", "A condition is not met"],
};

function officialLink(url, label = "Official page") {
  return /^https?:\/\//i.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : "";
}

function scholarshipCard(s) {
  const [stateClass, stateText] = STATE_CHIP[s.application_state] || ["", s.application_state];
  const verdict = VERDICT_CHIP[s.verdict];
  const cls = { met: "ok", not_met: "bad", unknown: "warn" };
  const open = (s.conditions || []).filter((c) => c.status === "unknown").length;
  return h`<div class="pcard">
    <h4 dir="auto">${esc(s.name)}</h4>
    <div class="uni">${esc(s.provider || "")}</div>
    <div class="row"><span class="chip ${stateClass}">${esc(stateText)}</span>${verdict ? `<span class="chip ${verdict[0]}">${esc(verdict[1])}</span>` : ""}</div>
    <dl>
      <dt>Covers</dt><dd dir="auto">${s.coverage ? esc(s.coverage) : unknown()}</dd>
      <dt>Study in</dt><dd>${s.study_countries?.length ? esc(s.study_countries.map((c) => COUNTRY[c] || c).join(", ")) : "Not restricted on the cited page"}</dd>
      <dt>Deadline</dt><dd>${fmtDate(s.application_deadline)}</dd>
    </dl>
    ${s.deadline_note ? `<p class="small muted">${esc(s.deadline_note)}</p>` : ""}
    ${s.note ? `<p class="small">${esc(s.note)}</p>` : ""}
    <details><summary class="small">${s.conditions ? `Conditions${open ? ` (${open} to check yourself)` : ""}` : "Conditions"}</summary>
      ${s.conditions ? s.conditions.map((c) => `<div class="crit"><span class="chip ${cls[c.status]}">${esc(c.status.replace("_", " "))}</span>
        <div><strong>${esc(c.condition)}</strong><div class="small">${esc(c.explanation)}</div>
        ${c.excerpt ? `<div class="small muted" dir="auto">“${esc(c.excerpt)}” ${officialLink(c.official_url, "Source")}</div>` : ""}</div></div>`).join("")
    : `<ul class="small">${(s.condition_labels || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`}</details>
    <p class="small muted">${officialLink(s.official_url)}${s.source_checked_on ? ` · page read ${esc(s.source_checked_on)}` : ""}
      · ${s.human_confirmed ? "confirmed by a person" : "not yet confirmed by a person"}</p>
  </div>`;
}

function scholarshipListHtml(items, notEligible) {
  const cards = (items || []).map(scholarshipCard).join("");
  const rejected = (notEligible || []).map((r) => `<li><strong>${esc(r.name)}</strong>: ${esc(r.reasons.join(" "))}</li>`).join("");
  return h`${cards ? `<div class="pcards">${cards}</div>` : ""}
    ${rejected ? `<details><summary class="small muted">${notEligible.length} scholarship(s) ruled out</summary><ul class="small">${rejected}</ul></details>` : ""}`;
}

function comparisonHtml(d) {
  const ps = d.programs;
  const row = (label, f) => `<tr><th>${label}</th>${ps.map((p) => `<td>${f(p)}</td>`).join("")}</tr>`;
  const nr = (v) => (v === "not recorded" || v === null || v === undefined ? unknown() : esc(v));
  return h`<div style="overflow-x:auto"><table class="cmp">
    ${row("Program", (p) => `<strong dir="auto">${esc(p.name)}</strong><div class="small muted">${esc(p.university)}</div>`)}
    ${row("Country", (p) => esc(COUNTRY[p.country] || p.country || ""))}
    ${row("Tuition", (p) => nr(p.tuition))}
    ${row("Language", (p) => (Array.isArray(p.languages) ? esc(p.languages.join(", ").toUpperCase()) : nr(p.languages)))}
    ${row("Duration (months)", (p) => nr(p.duration_months))}
    ${row("Deadline", (p) => nr(p.application_deadline))}
    ${ps.some((p) => p.eligibility) ? row("Your eligibility", (p) => nr(p.eligibility?.replace("_", " "))) : ""}
    ${row("Advantages", (p) => p.advantages.map((a) => `<div class="small">+ ${esc(a)}</div>`).join("") || unknown("—"))}
    ${row("Disadvantages", (p) => p.disadvantages.map((a) => `<div class="small">– ${esc(a)}</div>`).join("") || unknown("—"))}
    ${d.ranking ? row("Score", (p) => `${p.score ?? 0}<div class="small muted">${(p.score_breakdown || []).map(esc).join("<br>")}</div>`) : ""}
  </table></div>
  <p class="small muted">${d.ranking ? "Ranked only by: " + d.ranking_criteria.map(esc).join("; ") + ". " : ""}${d.notes.map(esc).join(" ")}</p>`;
}

// ------------------------------------------------------------------ chat
async function chatPage(convId) {
  const list = (await api("/api/conversations")).conversations;
  if (convId === "new" || (!convId && !list.length)) {
    const c = await api("/api/conversations", { method: "POST", body: {} });
    location.hash = `#/chat/${c.conversation_id}`; return;
  }
  if (!convId) { location.hash = `#/chat/${list[0].conversation_id}`; return; }
  const conv = await api(`/api/conversations/${convId}`);
  $app.innerHTML = h`
  <div class="chat-layout">
    <aside class="card chat-side">
      <a class="btn small" href="#/chat/new" style="width:100%;justify-content:center;margin-bottom:10px">+ New conversation</a>
      ${list.map((c) => `<a class="conv ${c.conversation_id === convId ? "active" : ""}" href="#/chat/${c.conversation_id}">
        <div class="t" dir="auto">${esc(c.title)}</div><div class="muted small">${new Date(c.updated_at).toLocaleDateString()}</div></a>`).join("")}
    </aside>
    <section class="card chat-main">
      <div class="row" style="justify-content:flex-end"><button class="btn light small" type="button" id="delconv">Delete conversation</button></div>
      <div class="messages" id="msgs"></div>
      <form class="composer" id="composer">
        <textarea id="input" dir="auto" placeholder="Ask in English or Arabic… e.g. عايز ماجستير علوم حاسب في ألمانيا" aria-label="Message"></textarea>
        <button class="btn" id="send" type="submit">Send</button>
      </form>
    </section>
  </div>`;
  const msgs = document.getElementById("msgs");
  if (!conv.messages.length) {
    msgs.innerHTML = h`<div class="empty"><h3>How can I help with your Master's plans?</h3>
      <div class="suggestions" style="justify-content:center">
        ${["I want a Master's in Computer Science in Germany", "عايز ماجستير في الذكاء الاصطناعي في بريطانيا", "Show me the cheapest English programs in Germany",
          "My GPA is 3.4 out of 4 and I studied Computer Engineering"].map((s) => `<button type="button" data-suggest="${esc(s)}" dir="auto">${esc(s)}</button>`).join("")}
      </div></div>`;
  }
  conv.messages.forEach((m) => msgs.insertAdjacentHTML("beforeend", messageHtml(m)));
  msgs.scrollTop = msgs.scrollHeight;
  const input = document.getElementById("input"), form = document.getElementById("composer");
  msgs.addEventListener("click", (ev) => {
    const s = ev.target.closest("[data-suggest]"); if (s) { input.value = s.dataset.suggest; form.requestSubmit(); }
  });
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", (ev) => { ev.preventDefault(); sendMessage(convId, input, msgs); });
  bindApprovals(msgs);
  document.getElementById("delconv").addEventListener("click", async () => {
    if (!confirm("Delete this conversation permanently? This cannot be undone.")) return;
    try { await api(`/api/conversations/${convId}?confirm=true`, { method: "DELETE" }); toast("Conversation deleted"); location.hash = "#/dashboard"; } catch (e) { toast(e.message); }
  });
}

const TOOL_LABEL = {
  program_search: "Searching programs", get_program_details: "Reading program details", eligibility: "Checking eligibility",
  application_readiness: "Checking requirements and documents",
  program_comparison: "Comparing programs", recall_memory: "Recalling earlier work", save_student_information: "Saving your information", profile_extraction: "Checking values",
  scholarship_search: "Searching scholarships", scholarship_match: "Matching scholarships", read_document: "Checking a document",
  create_application: "Creating application", get_application_status: "Reading application", update_application_status: "Preparing status change",
  manage_application_documents: "Updating documents", get_application_deadlines: "Reading deadlines", cancel_application_action: "Cancelling",
};

function messageHtml(m) {
  if (m.role === "user") return `<div class="msg user" dir="auto">${esc(m.content).replace(/\n/g, "<br>")}</div>`;
  const meta = m.metadata || {};
  const tools = (meta.tools || []).map((t) => `${t.ok ? "✓" : "✗"} ${TOOL_LABEL[t.name] || t.name}`).join(" · ");
  return h`<div class="msg assistant ${meta.error ? "error" : ""}">${md(m.content)}
    ${(meta.cards || []).map(cardHtml).join("")}
    ${tools ? `<div class="tools-line">Tools used: ${esc(tools)}</div>` : ""}</div>`;
}

function cardHtml(c) {
  if (c.type === "programs") {
    if (!c.programs.length) return "";
    return `<details ${c.programs.length <= 6 ? "open" : ""}><summary class="small muted">${c.total} matching program(s) — showing ${c.programs.length}</summary>
      <div class="pcards">${c.programs.map((p) => programCard(p)).join("")}</div></details>`;
  }
  if (c.type === "comparison") return `<details><summary class="small muted">Comparison table</summary>${comparisonHtml(c.data)}</details>`;
  if (c.type === "eligibility") return `<details><summary class="small muted">Eligibility details — ${esc(c.data.program?.name || "")}</summary>${eligibilityHtml(c.data)}</details>`;
  if (c.type === "readiness") return `<p class="small">${c.programs.slice(0, 10).map((p) => `<a href="#/program/${Number(p.program_id)}">${esc(p.name)}</a>`).join(" · ")}</p>`;
  if (c.type === "scholarships") return scholarshipListHtml(c.items, c.not_eligible);
  if (c.type === "memory") return c.items.length ? `<p class="small muted">Sources: ${c.items.map((m) => `<a href="#/chat/${esc(m.conversation_id)}">${esc(m.conversation)}, ${esc(m.created_at)}</a>`).join(" · ")}</p>` : "";
  if (c.type === "document") return `<p class="small"><span class="chip ${c.data.status === "accepted" ? "ok" : "bad"}">${c.data.status === "accepted" ? "Document checked" : "Document blocked"}</span> ${esc(c.data.file_name)}</p>`;
  if (c.type === "escalation") return escalationHtml(c);
  if (c.type === "approval") return h`<div class="approval" data-action="${esc(c.action_id)}"><strong>Approval needed</strong>
    <p class="small" dir="auto">${esc(c.summary)}</p><div class="row"><button class="btn small" data-approve="${esc(c.action_id)}">Approve</button>
    <button class="btn light small" data-cancel="${esc(c.action_id)}">Cancel</button></div></div>`;
  return "";
}

const REASON = {
  document_quarantined: "A document tried to give the assistant instructions", conflicting_sources: "Official sources disagree",
  repeated_tool_failure: "The same step kept failing", unsupported_answer: "An answer was not supported by the records",
};

function escalationHtml(e) {
  const c = e.context || {};
  const detail = [
    ...(c.conflicts || []).map((x) => `<li><strong>${esc(x.program)}</strong>, ${esc(x.fact)}: ${x.values.map(esc).join(" or ")}. ${x.sources.map((u, i) => officialLink(u, `Source ${i + 1}`)).join(" ")}</li>`),
    ...(c.documents || []).map((x) => `<li><strong>${esc(x.file_name)}</strong>: ${esc(x.reasons.join(", ").replace(/_/g, " "))}</li>`),
    ...(c.tool ? [`<li>${esc(TOOL_LABEL[c.tool] || c.tool)}: ${esc((c.error_codes || []).join(", ").replace(/_/g, " "))}</li>`] : []),
  ].join("");
  return h`<div class="approval"><strong>Needs a person: ${esc(REASON[e.reason] || e.reason)}</strong>
    ${detail ? `<ul class="small">${detail}</ul>` : ""}<p class="small">${esc(e.question)}</p>
    <p class="small muted">Rule: observed ${esc(e.observed)}, allowed ${esc(e.limit)}. <a href="#/oversight">Open reviews</a></p></div>`;
}

async function oversightPage() {
  const d = await api("/api/oversight");
  const open = d.reviews.filter((x) => x.status === "open");
  const label = (t) => esc(t.replace(/_/g, " "));
  $app.innerHTML = h`<h1>Reviews and activity</h1>
    <div class="card"><h3>How much may the assistant do alone?</h3>
      <label style="font-weight:400"><input type="radio" name="autonomy" value="automatic" style="width:auto" ${d.autonomy === "automatic" ? "checked" : ""}> Do reversible changes that I ask for</label>
      <label style="font-weight:400"><input type="radio" name="autonomy" value="ask_first" style="width:auto" ${d.autonomy === "ask_first" ? "checked" : ""}> Ask me before every change</label>
      <p class="small muted">Submitting, withdrawing and deleting always need your approval.</p></div>
    <h2>Waiting for a person (${open.length})</h2>
    ${open.length ? open.map((x) => `<div class="card" style="margin-bottom:12px">${escalationHtml(x.details)}
      <form class="row" data-review="${x.escalation_id}"><input name="resolution" required maxlength="500" placeholder="What did you find out?" aria-label="Resolution">
      <button class="btn small" type="submit">Mark as resolved</button></form></div>`).join("") : `<div class="card empty">Nothing is waiting.</div>`}
    <h2>What the assistant remembers</h2>
    <div class="card"><p class="small muted">Names and search filters from your look-ups. Each record is deleted after 180 days, or with its conversation.</p>
      ${d.memories.length ? `<table class="cmp">${d.memories.map((m) => `<tr><td class="small muted">${esc(m.created_at)}</td><td class="small"><a href="#/chat/${esc(m.conversation_id)}">${esc(m.summary)}</a></td>
      <td><button class="btn light small" type="button" data-forget="${m.memory_id}">Forget</button></td></tr>`).join("")}</table>` : `<div class="empty">Nothing saved yet.</div>`}</div>
    <h2>Activity</h2>
    <div class="card">${d.activity.length ? `<table class="cmp">${d.activity.map((a) => `<tr><td class="small muted">${esc(new Date(a.created_at).toLocaleString())}</td>
      <td>${label(a.actor)}</td><td>${label(a.event)}</td><td class="small">${esc(a.details.tool || a.details.reason || a.details.value || "").replace(/_/g, " ")}</td></tr>`).join("")}</table>` : `<div class="empty">No activity yet.</div>`}</div>`;
  $app.querySelectorAll("[name=autonomy]").forEach((i) => i.addEventListener("change", async () => {
    try { await api("/api/oversight/autonomy", { method: "PUT", body: { value: i.value } }); toast("Setting saved"); } catch (e) { toast(e.message); }
  }));
  $app.querySelectorAll("[data-forget]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete this record permanently? This cannot be undone.")) return;
    try { await api(`/api/oversight/memories/${b.dataset.forget}?confirm=true`, { method: "DELETE" }); oversightPage(); } catch (e) { toast(e.message); }
  }));
  $app.querySelectorAll("[data-review]").forEach((f) => f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try { await api(`/api/oversight/reviews/${f.dataset.review}/resolve`, { method: "POST", body: formValues(f) }); oversightPage(); } catch (e) { toast(e.message); }
  }));
}

function bindApprovals(root) {
  root.addEventListener("click", async (ev) => {
    const a = ev.target.closest("[data-approve],[data-cancel]");
    if (!a) return;
    const id = a.dataset.approve || a.dataset.cancel, approve = !!a.dataset.approve;
    a.disabled = true;
    try {
      const r = await api(`/api/actions/${id}/${approve ? "approve" : "cancel"}`, { method: "POST" });
      a.closest(".approval").innerHTML = !approve ? "Cancelled. Nothing was changed."
        : r.summary ? `<strong>Done:</strong> ${esc(r.summary)}.` : `<strong>Done:</strong> status changed from ${esc(r.old_status)} to ${esc(r.new_status)}.`;
    } catch (e) { toast(e.message); a.disabled = false; }
  });
}

async function sendMessage(convId, input, msgs) {
  const text = input.value.trim();
  if (!text) return;
  const btn = document.getElementById("send");
  input.value = ""; btn.disabled = true; input.disabled = true;
  msgs.querySelector(".empty")?.remove();
  msgs.insertAdjacentHTML("beforeend", messageHtml({ role: "user", content: text }));
  msgs.insertAdjacentHTML("beforeend", `<div class="msg assistant" id="pending"><span class="typing"><i></i><i></i><i></i></span><div class="status-line" id="status">Thinking…</div></div>`);
  msgs.scrollTop = msgs.scrollHeight;
  const status = document.getElementById("status");
  try {
    const res = await fetch(`/api/conversations/${convId}/messages`, {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "x-studyqa-request": "1" },
      body: JSON.stringify({ text }),
    });
    if (!res.ok) { let d = null; try { d = await res.json(); } catch {} throw new ApiError(res.status, d?.error); }
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        const line = chunk.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.type === "tool_start") status.textContent = `${TOOL_LABEL[ev.name] || ev.name}…`;
        else if (ev.type === "tool_end") status.textContent = ev.ok ? "Reading the results…" : `${TOOL_LABEL[ev.name] || ev.name} failed — handling it…`;
        else if (ev.type === "final") document.getElementById("pending").outerHTML = messageHtml(ev.message);
      }
    }
  } catch (e) {
    document.getElementById("pending").outerHTML = `<div class="msg assistant error">Could not send the message: ${errorText(e)}</div>`;
  } finally {
    btn.disabled = false; input.disabled = false; input.focus(); msgs.scrollTop = msgs.scrollHeight;
  }
}

// ------------------------------------------------------------------ programs explorer & details
async function programsPage() {
  $app.innerHTML = h`
  <h1>Program explorer</h1>
  <form class="card filters" id="ff">
    <div><label for="field">Field</label><input id="field" name="field" placeholder="e.g. Data Science"></div>
    <div><label for="country">Country</label><select id="country" name="country"><option value="">Any</option>
      <option value="DE">Germany</option><option value="GB">United Kingdom</option><option value="US">United States</option></select></div>
    <div><label for="language">Language</label><select id="language" name="language"><option value="">Any</option><option>English</option><option>German</option></select></div>
    <div><label for="max_tuition">Max tuition per year</label><input id="max_tuition" name="max_tuition" inputmode="decimal" placeholder="Any"></div>
    <div><label for="tuition_currency">Currency</label><select id="tuition_currency" name="tuition_currency"><option value="">—</option><option>EUR</option><option>USD</option><option>GBP</option></select></div>
    <div><label for="sort_by">Sort by</label><select id="sort_by" name="sort_by"><option value="name">Name</option><option value="tuition">Tuition</option><option value="deadline">Deadline</option><option value="university">University</option></select></div>
    <div><label><input type="checkbox" name="include_unknown_tuition" style="width:auto"> Include unknown tuition</label></div>
    <div><button class="btn" type="submit">Search</button></div>
  </form>
  <div id="res" style="margin-top:16px"></div>`;
  const f = document.getElementById("ff"), res = document.getElementById("res");
  let offset = 0;
  const run = async () => {
    const v = formValues(f), filters = { limit: 24, offset, sort_by: v.sort_by || "name" };
    if (v.field) filters.field = v.field;
    if (v.country) filters.country = v.country;
    if (v.language) filters.language = v.language;
    if (v.max_tuition) { filters.max_tuition = Number(v.max_tuition); filters.tuition_currency = v.tuition_currency || ""; }
    if (f.include_unknown_tuition.checked) filters.include_unknown_tuition = true;
    res.innerHTML = `<div class="empty"><span class="typing"><i></i><i></i><i></i></span></div>`;
    try {
      const d = await api("/api/programs/search", { method: "POST", body: { filters } });
      res.innerHTML = d.total_matches ? h`<p class="muted">${d.total_matches} programs · showing ${offset + 1}–${offset + d.returned}</p>
        <div class="pcards">${d.programs.map((p) => programCard(p)).join("")}</div>
        <div class="row" style="margin-top:14px">${offset ? '<button class="btn light" id="prev">Previous</button>' : ""}
        ${offset + d.returned < d.total_matches ? '<button class="btn light" id="next">Next</button>' : ""}</div>
        <p class="small muted">${d.notes.map(esc).join(" ")}</p>`
        : `<div class="card empty">No programs match these filters. Try removing a filter.</div>`;
      document.getElementById("prev")?.addEventListener("click", () => { offset = Math.max(0, offset - 24); run(); });
      document.getElementById("next")?.addEventListener("click", () => { offset += 24; run(); });
    } catch (e) { res.innerHTML = `<div class="card form-error">${errorText(e)}</div>`; }
  };
  f.addEventListener("submit", (ev) => { ev.preventDefault(); offset = 0; run(); });
  run();
}

async function scholarshipsPage() {
  $app.innerHTML = h`
  <h1>Scholarships</h1>
  <form class="card filters" id="sf">
    <div><label for="study_country">Study in</label><select id="study_country" name="study_country"><option value="">Any</option>
      <option value="DE">Germany</option><option value="GB">United Kingdom</option><option value="US">United States</option></select></div>
    <div><label><input type="checkbox" name="include_closed" style="width:auto"> Include closed cycles</label></div>
    <div class="row"><button class="btn" type="submit" value="match">Match to my profile</button>
      <button class="btn light" type="submit" value="search">Show all</button></div>
  </form>
  <div id="sres" style="margin-top:16px"></div>`;
  const f = document.getElementById("sf"), res = document.getElementById("sres");
  const run = async (mode) => {
    const filters = { limit: 20 };
    if (f.study_country.value) filters.study_country = f.study_country.value;
    if (f.include_closed.checked) filters.include_closed = true;
    res.innerHTML = `<div class="empty"><span class="typing"><i></i><i></i><i></i></span></div>`;
    try {
      const d = await api(`/api/scholarships/${mode}`, { method: "POST", body: { filters } });
      const items = mode === "match" ? d.matches : d.scholarships;
      const missing = d.missing_information?.length
        ? `<p class="small">Add to your <a href="#/profile">profile</a> for a better match: ${esc(d.missing_information.join(", "))}.</p>` : "";
      res.innerHTML = h`<p class="muted">${items.length} scholarship(s) shown</p>${missing}${scholarshipListHtml(items, d.not_eligible)}
        <p class="small muted">${d.notes.map(esc).join(" ")}</p>`;
    } catch (e) { res.innerHTML = `<div class="card form-error">${errorText(e)}</div>`; }
  };
  f.addEventListener("submit", (ev) => { ev.preventDefault(); run(ev.submitter?.value || "match"); });
  run("match");
}

const GROUP_NAME = { all: "All students", eu_eea: "EU/EEA students", non_eu_eea: "Students from outside the EU/EEA", home: "UK (home) students", international: "International students" };

function payingHtml(p) {
  const fees = (p.costs || []).map((c) => `<div class="crit"><div><strong>${esc(GROUP_NAME[c.applicant_group] || c.applicant_group)}: ${esc(c.text)}</strong>
    ${c.note ? `<div class="small">${esc(c.note)}</div>` : ""}
    <div class="small muted" dir="auto">${c.excerpt ? `“${esc(c.excerpt)}” ` : ""}${officialLink(c.source_url, "Official fee page")} · checked ${esc(c.checked_on)}</div></div></div>`).join("");
  return `<h3 style="margin-top:0">Paying for this program</h3>${fees || `<p>${esc(p.tuition_text)}</p>
    <p class="small muted">We have not checked this fee on the official page yet. ${officialLink(p.program_url, "Ask the university")}</p>`}`;
}

async function loadFunding(p) {
  const box = document.getElementById("funding");
  try {
    const d = await api("/api/scholarships/match", { method: "POST", body: { filters: { program_id: p.program_id, include_closed: true, limit: 20 } } });
    const none = `<p>We have no scholarship recorded that fits this program and your profile. Plan for the full cost: ${esc(p.tuition_text)}, plus living costs.</p>`;
    const missing = d.missing_information?.length ? `<p class="small">Add to your <a href="#/profile">profile</a> for a better match: ${esc(d.missing_information.join(", "))}.</p>` : "";
    box.innerHTML = `<h4>Scholarships you can check</h4>${d.matches.length ? "" : none}${missing}${scholarshipListHtml(d.matches, d.not_eligible)}
      <p class="small muted">Meeting the listed conditions does not guarantee an award.</p>`;
  } catch (e) { box.innerHTML = `<div class="form-error">${errorText(e)}</div>`; }
}

async function programPage(id) {
  const d = await api(`/api/programs/${Number(id)}`);
  const p = d.programs[0];
  if (!p) { $app.innerHTML = `<div class="card empty">Program not found.</div>`; return; }
  $app.innerHTML = h`
  <a href="#/programs" class="small">← Back to programs</a>
  <div class="card" style="margin-top:10px">
    <h1 dir="auto">${esc(p.name)}</h1>
    ${p.review?.current_name ? `<p>The university now calls this program <strong dir="auto">${esc(p.review.current_name)}</strong>.</p>` : ""}
    <p class="muted">${esc(p.university.name)} · ${esc(COUNTRY[p.university.country] || p.university.country || "")}${p.university.city ? " · " + esc(p.university.city) : ""}</p>
    <div class="grid three">
      <div><div class="muted small">Tuition</div><div>${esc(p.tuition_text)}</div></div>
      <div><div class="muted small">Deadline</div><div class="stat" style="font-size:1.2rem">${fmtDate(p.application_deadline)}</div><div class="small muted">${{ official: "next date on the official page", estimated: "estimate, confirm officially" }[p.deadline_status] || "not verified"}</div></div>
      <div><div class="muted small">Language · Duration</div><div class="stat" style="font-size:1.2rem">${p.languages.length ? esc(p.languages.join(", ").toUpperCase()) : unknown()} · ${p.duration_months ? p.duration_months + " mo" : unknown()}</div></div>
    </div>
    <div class="row" style="margin:16px 0">
      <button class="btn small" id="track">Track application</button>
      ${p.program_url ? `<a class="btn secondary small" href="${esc(p.program_url)}" target="_blank" rel="noopener">Official page</a>` : ""}
      <button class="btn light small" data-compare="${p.program_id}">+ Compare</button>
      <button class="btn light small" id="elig">Check my eligibility</button>
    </div>
    <div id="eligbox"></div>
    ${p.review ? `<section id="readiness" class="card section"><span class="typing"><i></i><i></i><i></i></span></section>` : ""}
    ${trustHtml(p)}
    <section id="paying" class="card section">${payingHtml(p)}<div id="funding"><span class="typing"><i></i><i></i><i></i></span></div></section>
    ${programFieldHtml(p)}
    ${p.availability_evidence ? `<div class="card"><strong>Official closure notice</strong><p>${esc(p.availability_evidence.excerpt)}</p><a href="${esc(p.availability_evidence.source_url)}" target="_blank" rel="noopener">Official source</a></div>` : ''}
    ${enrichmentProvenanceHtml(p)}
    ${researchObservationsHtml(p)}
    ${(p.scholarship_opportunities || []).length ? `<h3>Scholarship opportunities</h3>${p.scholarship_opportunities.map(s => `<details class="card"><summary>${esc(s.name)}${s.coverage ? ' · '+esc(s.coverage) : ''}</summary><p style="white-space:pre-wrap">${esc(s.eligibility || '')}</p><p class="small muted">University opportunity; check program eligibility and current availability. Automatically extracted, awaiting review.</p><a href="${esc(s.source_url)}" target="_blank" rel="noopener">Official source</a>${s.regulation ? ` · <a href="${esc(s.regulation.source_url)}" target="_blank" rel="noopener">Official regulation</a>` : ''}</details>`).join('')}` : ''}
    ${p.review ? "" : `<h3>Admission requirements</h3>` + (p.requirements_text ? `<pre class="req" dir="auto">${esc(p.requirements_text)}</pre>` : unknown("No requirements recorded — check the official page."))}
    <h3>Description</h3>${p.description ? `<pre class="req" dir="auto">${esc(p.description)}</pre>` : unknown("No description recorded.")}
    <p class="small muted">${d.notes.map(esc).join(" ")} Catalogue source: ${p.source_url ? `<a href="${esc(p.source_url)}" target="_blank" rel="noopener">${/studyqa/i.test(p.source_url) ? "StudyQA" : "official page"}</a>` : "unknown"}</p>
  </div>`;
  loadFunding(p);
  if (p.review) loadReadiness(p.program_id);
  document.getElementById("elig").addEventListener("click", async () => {
    const box = document.getElementById("eligbox");
    box.innerHTML = `<span class="typing"><i></i><i></i><i></i></span>`;
    try { box.innerHTML = `<div class="card" style="margin-bottom:14px">${eligibilityHtml(await api(`/api/programs/${p.program_id}/eligibility`))}</div>`; }
    catch (e) { box.innerHTML = `<div class="form-error">${errorText(e)}</div>`; }
  });
  document.getElementById("track").addEventListener("click", async () => {
    try { await api("/api/applications", { method: "POST", body: { program_id: p.program_id } }); toast("Application tracking started"); location.hash = "#/applications"; }
    catch (e) { toast(e.message); }
  });
}

// ------------------------------------------------------------------ requirements, readiness and documents
const READY_CHIP = { satisfied: "ok", not_satisfied: "bad", missing_document: "bad", missing_information: "warn", uploaded: "ok", needs_review: "warn" };
const READY_GROUPS = [["academic", "Academic eligibility"], ["language", "Language proficiency"], ["document", "Application documents"], ["additional", "Additional requirements"]];
const VERDICT = { eligible: ["ok", "You meet the published academic and language rules"], not_eligible: ["bad", "At least one published rule is not met"],
  needs_review: ["warn", "Some published rules still need a check"] };
const DOC_STATUS = { uploaded: ["", "Uploaded, not verified"], read: ["warn", "Values found, please check them"], unreadable: ["warn", "No readable text"],
  quarantined: ["bad", "Set aside"], confirmed: ["ok", "Checked by you"] };
const FIELD_NAME = { gpa: "GPA", gpa_scale: "GPA scale", bachelor_degree: "Degree", bachelor_field: "Field of study", graduation_year: "Graduation year",
  ielts_score: "IELTS", ielts_lowest: "Lowest IELTS part", toefl_score: "TOEFL", english_level: "English level", german_level: "German level" };

function readinessItem(i) {
  const action = !i.action ? "" : i.action.type === "upload"
    ? `<button class="btn light small" type="button" data-upload="${esc(i.action.document_type)}">${esc(i.action.label)}</button>`
    : `<a class="btn light small" href="#/profile">${esc(i.action.label)}</a>`;
  return `<div class="crit" data-status="${esc(i.status)}"><span class="chip ${READY_CHIP[i.status] || ""}">${esc(i.status_text)}</span>
    <div class="grow"><strong dir="auto">${esc(i.requirement)}</strong><div class="small">${esc(i.explanation)}</div>
    <details class="small muted"><summary>Official wording</summary><span dir="auto">“${esc(i.excerpt)}”</span> ${officialLink(i.source_url, "Source")} · checked ${esc(i.checked_on)}</details>
    ${action}</div></div>`;
}

function readinessHtml(r) {
  const s = r.summary, [cls, text] = VERDICT[s?.overall] || ["warn", "Not checked yet"];
  const part = (key, label) => (s[key].required ? `<div><div class="muted small">${label}</div><div class="stat">${s[key].done} of ${s[key].required}</div></div>` : "");
  const steps = s?.next_steps.length ? `<h4>Next steps</h4><ol class="small">${s.next_steps.map((x) => `<li>${esc(x.label)}</li>`).join("")}</ol>` : "";
  const dates = (r.deadlines || []).map((d) => `<li>${esc(d.intake)}: ${esc(d.closes_on)}${d.year_stated ? "" : " (the page gives no year)"}${d.applicant_group === "all" ? "" : ", " + esc(GROUP_NAME[d.applicant_group].toLowerCase())}
    ${d.open ? "" : '<span class="chip bad">passed</span>'} ${officialLink(d.source_url, "Source")}${d.note ? `<div class="muted">${esc(d.note)}</div>` : ""}</li>`).join("");
  return h`<h3 style="margin-top:0">Admission requirements and application readiness</h3>
    ${r.program_status && r.program_status !== "active" ? `<div class="form-error">${esc(r.notes[0])}</div>` : ""}
    ${r.items.length ? `<p><span class="chip ${cls}" id="verdict">${esc(text)}</span></p>
    <div class="grid four" id="ready-counts">${part("academic", "Academic rules met")}${part("language", "Language rules met")}${part("documents", "Documents available")}${part("additional", "Other steps checked")}</div>${steps}` : ""}
    <div id="upbox"></div>
    ${READY_GROUPS.map(([key, title]) => { const mine = r.items.filter((i) => i.category === key); return mine.length ? `<h4>${title}</h4>${mine.map(readinessItem).join("")}` : ""; }).join("")}
    ${dates ? `<h4>Official deadlines</h4><ul class="small">${dates}</ul>` : ""}
    <p class="small muted">${r.notes.slice(r.program_status && r.program_status !== "active" ? 1 : 0).map(esc).join(" ")} ${officialLink(r.official_url, "Official program page")} · checked ${esc(r.checked_on)}</p>`;
}

async function loadReadiness(id) {
  const box = document.getElementById("readiness");
  if (!box) return;
  try { box.innerHTML = readinessHtml(await api(`/api/programs/${id}/readiness`)); } catch (e) { box.innerHTML = `<div class="form-error">${errorText(e)}</div>`; return; }
  box.onclick = async (ev) => {
    const b = ev.target.closest("[data-upload]");
    if (!b) return;
    const up = document.getElementById("upbox");
    const d = await api("/api/documents");
    up.innerHTML = uploadFormHtml(d, { type: b.dataset.upload, programId: id });
    bindUpload(up, d, () => loadReadiness(id), id);
    up.scrollIntoView({ behavior: "smooth", block: "center" });
  };
}

function uploadFormHtml(d, { type = "", programId = null, replaces = null } = {}) {
  return h`<form class="approval" data-docform><strong>${replaces ? "Replace the file" : "Add a file"}</strong><div class="form-error" hidden></div>
    <div class="fields"><div><label for="doctype">Type</label><select id="doctype" name="doctype">${Object.entries(d.types).map(([k, v]) => `<option value="${esc(k)}" ${k === type ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
      <div><label for="docfile">File <span class="opt">(PDF, TXT, PNG or JPG, up to 5 MB)</span></label><input id="docfile" name="docfile" type="file" accept=".pdf,.txt,.png,.jpg,.jpeg" required></div></div>
    ${programId ? `<label style="font-weight:400"><input type="checkbox" name="only" style="width:auto" ${d.program_specific.includes(type) ? "checked" : ""}> Use this file for this program only</label>` : ""}
    <div class="row" style="margin-top:10px"><button class="btn small" type="submit" data-replaces="${replaces || ""}">Upload</button><button class="btn light small" type="button" data-close>Close</button></div>
    <p class="small muted">Only you can open your files. They stay on this server and are not sent to the AI model.</p></form>`;
}

function valuesHtml(d) {
  const rows = Object.entries(d.extracted || {});
  if (!rows.length || d.status !== "read") return "";
  return `<form data-values="${Number(d.document_id)}"><p class="small">We read these values. Check them against your file. Only ticked values go to your profile.</p>
    ${rows.map(([k, v]) => `<label style="font-weight:400"><input type="checkbox" name="field" value="${esc(k)}" style="width:auto" checked> ${esc(FIELD_NAME[k] || k)}: <strong dir="auto">${esc(v.value)}</strong> <span class="small muted" dir="auto">“${esc(v.excerpt)}”</span></label>`).join("")}
    <button class="btn small" type="submit">Confirm</button></form>`;
}

function bindValues(root, done) {
  root.querySelectorAll("[data-values]").forEach((f) => f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fields = [...f.querySelectorAll("[name=field]:checked")].map((i) => i.value);
    try {
      const r = await api(`/api/documents/${f.dataset.values}/confirm`, { method: "POST", body: { fields } });
      if (!r.saved) return toast(r.invalid_fields.map((x) => `${FIELD_NAME[x.field] || x.field}: ${x.reason}`).join("; "));
      toast("Confirmed"); done();
    } catch (e) { toast(e.message); }
  }));
}

function bindUpload(root, d, done, programId) {
  const f = root.querySelector("[data-docform]");
  f.querySelector("[data-close]").addEventListener("click", () => (root.innerHTML = ""));
  f.doctype.addEventListener("change", () => { if (f.only) f.only.checked = d.program_specific.includes(f.doctype.value); });
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const file = f.docfile.files[0], button = f.querySelector("[type=submit]");
    if (!file) return formErrors(f, { message: "Choose a file." });
    if (file.size > 5000000) return formErrors(f, { message: "The file is larger than 5 MB." });
    const q = new URLSearchParams({ document_type: f.doctype.value, file_name: file.name });
    if (f.only?.checked) q.set("program_id", programId);
    if (button.dataset.replaces) q.set("replaces", button.dataset.replaces);
    button.disabled = true;
    try {
      const res = await fetch(`/api/documents?${q}`, { method: "POST", credentials: "same-origin", headers: { "x-studyqa-request": "1", "Content-Type": "application/octet-stream" }, body: file });
      const row = await res.json();
      if (!res.ok) throw new ApiError(res.status, row.error);
      toast("File saved");
      await done();   // the status changes at once, also when the student does not confirm the values
      const values = programId ? valuesHtml(row) : "", box = document.getElementById("upbox");
      if (!values || !box) return;   // the documents page lists the values itself
      box.innerHTML = `<div class="approval"><strong>${esc(row.file_name)}</strong>${values}</div>`;
      bindValues(box, done);
    } catch (e) { formErrors(f, e); button.disabled = false; }
  });
}

async function documentsPage() {
  const d = await api("/api/documents");
  $app.innerHTML = h`<div class="row spread"><h1>Your documents</h1><button class="btn" id="add">Add a file</button></div>
    <p class="muted">Upload a file once and use it for every program. A motivation letter belongs to one program, so add it from the program's page.</p>
    <div id="upbox"></div>
    ${d.documents.length ? d.documents.map((x) => { const [cls, text] = DOC_STATUS[x.status]; return `<div class="card" style="margin-bottom:12px" data-doc="${Number(x.document_id)}">
      <div class="row spread"><div><strong dir="auto">${esc(x.file_name)}</strong><div class="small muted">${esc(x.type_name)} · ${Math.max(1, Math.round(x.size_bytes / 1000))} KB · ${esc(x.updated_at.slice(0, 10))}
        ${x.program_id ? ` · for <a href="#/program/${Number(x.program_id)}">program ${Number(x.program_id)}</a>` : ""}</div></div><span class="chip ${cls}">${text}</span></div>
      ${x.note ? `<p class="small">${esc(x.note)}</p>` : ""}${valuesHtml(x)}
      <div class="row" style="margin-top:8px"><a class="btn light small" href="/api/documents/${Number(x.document_id)}/file">Download</a>
        <button class="btn light small" data-replace="${Number(x.document_id)}" data-type="${esc(x.document_type)}" data-program="${x.program_id || ""}">Replace</button>
        ${["uploaded", "unreadable"].includes(x.status) ? `<button class="btn light small" data-checked="${Number(x.document_id)}">I checked this file</button>` : ""}
        <button class="btn light small" data-delete="${Number(x.document_id)}">Delete</button></div></div>`; }).join("") : `<div class="card empty">No files yet.</div>`}`;
  const up = document.getElementById("upbox");
  document.getElementById("add").addEventListener("click", () => { up.innerHTML = uploadFormHtml(d, { type: "transcript" }); bindUpload(up, d, documentsPage); });
  bindValues($app, documentsPage);
  $app.querySelectorAll("[data-replace]").forEach((b) => b.addEventListener("click", () => {
    const programId = Number(b.dataset.program) || null;
    up.innerHTML = uploadFormHtml(d, { type: b.dataset.type, replaces: b.dataset.replace, programId });
    if (programId) up.querySelector("[name=only]").checked = true;
    bindUpload(up, d, documentsPage, programId); up.scrollIntoView({ block: "center" });
  }));
  $app.querySelectorAll("[data-checked]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/documents/${b.dataset.checked}/confirm`, { method: "POST", body: { fields: [] } }); documentsPage(); } catch (e) { toast(e.message); }
  }));
  $app.querySelectorAll("[data-delete]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete this file permanently? This cannot be undone.")) return;
    try { await api(`/api/documents/${b.dataset.delete}?confirm=true`, { method: "DELETE" }); toast("File deleted"); documentsPage(); } catch (e) { toast(e.message); }
  }));
}

// ------------------------------------------------------------------ compare
async function comparePage() {
  const ids = compareList();
  $app.innerHTML = h`<h1>Compare programs</h1>
    <div class="card"><p class="muted">Selected: ${ids.length ? ids.map((i) => `<span class="chip">#${i}</span>`).join("") : "none — use “+ Compare” on program cards."}</p>
    <div class="row"><label style="margin:0"><input type="checkbox" id="cheap" style="width:auto"> Rank lower tuition higher</label>
      <label style="margin:0"><input type="checkbox" id="short" style="width:auto"> Rank shorter programs higher</label>
      <button class="btn" id="go" ${ids.length < 2 ? "disabled" : ""}>Compare</button>
      <button class="btn light" id="clear">Clear selection</button></div></div>
    <div id="out" style="margin-top:16px"></div>`;
  document.getElementById("clear").addEventListener("click", () => { sessionStorage.removeItem("compare"); comparePage(); });
  document.getElementById("go").addEventListener("click", async () => {
    const out = document.getElementById("out"), prefs = {};
    if (document.getElementById("cheap").checked) prefs.prefer_lower_tuition = true;
    if (document.getElementById("short").checked) prefs.prefer_shorter_duration = true;
    out.innerHTML = `<span class="typing"><i></i><i></i><i></i></span>`;
    try { out.innerHTML = `<div class="card">${comparisonHtml(await api("/api/programs/compare", { method: "POST", body: { program_ids: ids, preferences: Object.keys(prefs).length ? prefs : null } }))}</div>`; }
    catch (e) { out.innerHTML = `<div class="card form-error">${errorText(e)}</div>`; }
  });
}

// ------------------------------------------------------------------ applications
async function applicationsPage(appId) {
  if (appId) return applicationDetail(Number(appId));
  const d = await api("/api/applications");
  const cls = { verified: "ok", official: "ok", estimated: "warn", missing: "bad" };
  $app.innerHTML = h`<h1>Applications</h1>
    <p class="muted">Tracking only — Faster Master never submits anything to universities. Start tracking from a program's page.</p>
    ${d.deadlines.length ? `<div class="grid two">${d.deadlines.map((a) => `<a class="card" href="#/applications/${a.application_id}" style="text-decoration:none">
      <h3 dir="auto">${esc(a.program)}</h3><div class="muted">${esc(a.university)}</div>
      <div class="row" style="margin-top:8px"><span class="chip">${esc(a.status.replace(/_/g, " "))}</span>
      <span class="chip ${cls[a.deadline_status]}">${a.deadline ? esc(a.deadline) + " · " : ""}${esc(a.deadline_status)} deadline</span>
      ${a.days_remaining !== null ? `<span class="small muted">${a.passed ? "passed" : a.days_remaining + " days left"}</span>` : ""}</div></a>`).join("")}</div>`
      : `<div class="card empty"><p>No tracked applications yet. Open a program and press "Track application".</p><a class="btn" href="#/programs">Find a program</a></div>`}`;
}

async function applicationDetail(id) {
  const a = await api(`/api/applications/${id}`);
  $app.innerHTML = h`<a href="#/applications" class="small">← Applications</a>
  <div class="card" style="margin-top:10px"><h1 dir="auto">${esc(a.program.name)}</h1><p class="muted">${esc(a.program.university)}</p>
    <p><a href="#/program/${Number(a.program.program_id)}">Requirements and documents for this program</a></p>
    <p>Status: <span class="chip">${esc(a.status.replace(/_/g, " "))}</span> · Deadline: ${a.deadline.deadline ? esc(a.deadline.deadline) : unknown()} <span class="chip">${esc(a.deadline.deadline_status)}</span></p>
    <h3>What is your next step?</h3>
    <div class="row">${a.allowed_next_statuses.map((s) => `<button class="btn light small" data-status="${s.status}">${esc(s.status.replace(/_/g, " "))}${s.requires_confirmation ? " (needs approval)" : ""}</button>`).join("") || '<span class="muted">Final status — no further changes.</span>'}</div>
    <div id="approvals"></div>
    <h3 style="margin-top:20px">Documents</h3>
    ${a.documents.length ? `<ul class="list">${a.documents.map((d) => `<li class="row spread"><span>${esc(d.document_type)}</span><span class="chip ${d.status === "verified" ? "ok" : d.status === "required" ? "warn" : ""}">${esc(d.status)}</span></li>`).join("")}</ul>` : unknown("No documents tracked.")}
    <form class="row" id="docf" style="margin-top:10px"><input name="document_type" placeholder="Add required document, e.g. CV" style="max-width:300px"><button class="btn light small">Add</button></form>
    <h3 style="margin-top:20px">History</h3>
    <ul class="list">${a.history.map((x) => `<li class="small">${new Date(x.changed_at).toLocaleString()} — ${esc(x.old_status || "created")} → <strong>${esc(x.new_status)}</strong> <span class="muted">${esc(x.changed_by)}${x.note ? " · " + esc(x.note) : ""}</span></li>`).join("")}</ul>
  </div>`;
  const box = document.getElementById("approvals");
  bindApprovals(box);
  box.addEventListener("click", () => setTimeout(() => box.querySelector(".approval strong")?.textContent === "Done:" && applicationDetail(id), 400));
  $app.querySelectorAll("[data-status]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const r = await api(`/api/applications/${id}/status`, { method: "POST", body: { new_status: b.dataset.status } });
      if (r.result === "confirmation_required") box.innerHTML = cardHtml({ type: "approval", action_id: r.action_id, summary: r.summary });
      else applicationDetail(id);
    } catch (e) { toast(e.message); }
  }));
  document.getElementById("docf").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const t = ev.target.document_type.value.trim(); if (!t) return;
    try { await api(`/api/applications/${id}/documents`, { method: "POST", body: { operation: "add_required", document_type: t } }); applicationDetail(id); }
    catch (e) { toast(e.message); }
  });
}

// ------------------------------------------------------------------ profile
async function profilePage() {
  const p = await api("/api/profile");
  const pr = p.profile, un = p.summary.unrestricted;
  const inp = (n, l, val, ph = "") => `<div><label for="${n}">${l}</label><input id="${n}" name="${n}" value="${esc(val ?? "")}" placeholder="${esc(ph)}" dir="auto"></div>`;
  $app.innerHTML = h`<h1>Your profile</h1>
  <form class="card" id="pf" novalidate>
    <div class="form-error" hidden></div>
    <h3>Personal information</h3>
    <div class="fields">${inp("name", "Full name", pr.name)}${inp("email", "Email", pr.email)}${inp("age", "Age", pr.age)}${inp("nationality", "Nationality", pr.nationality, "e.g. Egypt")}</div>
    <h3 style="margin-top:18px">Academic information <span class="muted small">(optional)</span></h3>
    <div class="fields">${inp("bachelor_field", "Field / major", pr.bachelor_field)}${inp("university_name", "University", pr.university_name)}
      ${inp("bachelor_degree", "Degree title", pr.bachelor_degree)}${inp("graduation_year", "Graduation year", pr.graduation_year)}
      ${inp("gpa", "GPA", pr.gpa)}${inp("gpa_scale", "GPA scale", pr.gpa_scale, "leave empty if unknown")}
      ${inp("ielts_score", "IELTS", pr.ielts_score)}${inp("toefl_score", "TOEFL iBT", pr.toefl_score)}${inp("ielts_lowest", "Lowest IELTS part score", pr.ielts_lowest)}${inp("english_level", "English level (CEFR)", pr.english_level, "e.g. C1")}${inp("german_level", "German level (CEFR)", pr.german_level, "e.g. A1")}</div>
    <h3 style="margin-top:18px">Preferences</h3>
    <div class="fields">${inp("preferred_countries", "Preferred countries (comma separated)", (pr.preferred_countries || []).join(", "), "e.g. Germany, UK")}
      ${inp("preferred_fields", "Fields of interest (comma separated)", (pr.preferred_fields || []).join(", "))}
      ${inp("max_budget", "Max tuition budget", pr.max_budget)}${inp("preferred_currency", "Budget currency", pr.preferred_currency, "EUR, USD or GBP")}
      ${inp("preferred_language", "Preferred language", pr.preferred_language, "e.g. English")}${inp("desired_degree", "Desired degree", pr.desired_degree, "e.g. Master")}</div>
    <div class="row" style="margin-top:10px">${["country", "budget", "language"].map((k) => `<label style="margin:0;font-weight:400"><input type="checkbox" name="any_${k}" style="width:auto" ${un.includes(k) ? "checked" : ""}> Any ${k} is fine</label>`).join("")}</div>
    <div class="row" style="margin-top:18px"><button class="btn" type="submit">Save changes</button><span class="muted small">Empty fields stay unknown — that's fine.</span></div>
  </form>`;
  const f = document.getElementById("pf");
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const v = formValues(f), values = {}, clear = [];
    const lists = ["preferred_countries", "preferred_fields"];
    const all = ["name", "email", "age", "nationality", "bachelor_field", "university_name", "bachelor_degree", "graduation_year", "gpa", "gpa_scale",
      "ielts_score", "ielts_lowest", "toefl_score", "english_level", "german_level", "max_budget", "preferred_currency", "preferred_language", "desired_degree", ...lists];
    for (const k of all) {
      if (v[k] !== undefined) values[k] = lists.includes(k) ? v[k].split(",").map((s) => s.trim()).filter(Boolean) : v[k];
      else if (pr[k] !== null && pr[k] !== undefined && !(Array.isArray(pr[k]) && !pr[k].length) && !["name", "email"].includes(k)) clear.push(k);
    }
    const add = [], remove = [];
    ["country", "budget", "language"].forEach((k) => (f[`any_${k}`].checked ? add : remove).push(k));
    try {
      const r = await api("/api/profile", { method: "PUT", body: { values, clear, unrestricted_add: add, unrestricted_remove: remove.filter((k) => un.includes(k)) } });
      if (!r.saved) return formErrors(f, { invalid: r.invalid_fields });
      toast("Profile saved"); profilePage();
    } catch (e) { formErrors(f, e); }
  });
}

router();
