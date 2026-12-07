// Review web app for knowledge packages. Reads the package's export (export.json next to this file, or
// ?export=URL), shows every fact with its sources, check, review history, open questions and conflicts,
// and lets a reviewer mark facts Stämmer / Fel / Oklart with a comment. Marks are kept in this browser
// (localStorage) with the fingerprint of the version that was marked, and exported as a
// knowledge-review-export file for `kp review import`. The app computes no review state of its own:
// the export carries it. Only needs_recheck and validity depend on today's date (dates.js).

import { needsRecheck, todayIn, validity } from "./dates.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);

/** Build an element. Text is always set as text, never parsed as HTML. */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};

const LOCATOR = { section: "avsnitt", provision: "bestämmelse", table: "tabell", api_field: "API-fält", page: "sida",
  paragraph: "stycke", figure: "figur", other: "plats" };
const CHECK = { supported: "stöds av källan", partially_supported: "delvis stöd i källan", unsupported: "saknar stöd i källan",
  conflict: "källorna säger olika", not_checked: "inte kontrollerad" };
const BY = { agent: "AI-agent", human: "människa" };

let D, today, marksKey, marks, factsById, current = null;

function statusClass(s) {
  return s === "human_approved" ? "ok" : (s === "human_disputed" || s === "unsupported" || s === "source_conflict") ? "bad"
    : s === "human_unclear" || s === "agent_partially_supported" ? "warn" : "";
}

/** A mark counts only for the version of the fact it was made on. */
const validMark = (f) => { const m = marks[f.id]; return m && m.verdict && m.fingerprint === f.fingerprint ? m : null; };
const staleMark = (f) => { const m = marks[f.id]; return m && m.verdict && m.fingerprint !== f.fingerprint ? m : null; };
const recheck = (f) => needsRecheck(f.review_by_effective, today);
const attention = (f) => f.review.needs_rereview || recheck(f);

function chips(f) {
  const L = D.labels;
  const out = [h("span", { class: `chip ${statusClass(f.status)}` }, L.status[f.status])];
  if (f.review.needs_rereview) out.push(h("span", { class: "chip warn" }, "Ändrad sedan granskningen"));
  if (recheck(f)) out.push(h("span", { class: "chip warn" }, "Granskningsdatum passerat"));
  const v = validity(f.valid_from, f.valid_to, today);
  if (v === "expired" || v === "not_yet_valid") out.push(h("span", { class: "chip warn" }, L.validity[v]));
  if (f.check.basis === "synthesis") out.push(h("span", { class: "chip" }, basisLabel("synthesis")));
  if (f.observed_on) out.push(h("span", { class: "chip" }, `${D.labels.observed_on || "Beskriver läget den"} ${f.observed_on}`));
  if (f.conflicts.length) out.push(h("span", { class: "chip bad" }, "Källkonflikt"));
  if (f.open_questions.length) out.push(h("span", { class: "chip" }, "Öppen fråga"));
  const m = validMark(f);
  if (m) out.push(h("span", { class: "chip" }, `Min markering: ${L.verdict[m.verdict]}`));
  if (staleMark(f)) out.push(h("span", { class: "chip warn" }, "Min markering gäller en äldre version"));
  return h("span", { class: "chips" }, out);
}

function filtered() {
  const q = $("q").value.trim().toLocaleLowerCase("sv");
  const topic = $("topic").value, status = $("status").value, review = $("review").value, mine = $("mine").value;
  return D.facts.filter((f) => {
    if (topic && !f.topics.includes(topic)) return false;
    if (status && f.status !== status) return false;
    if (review === "attention" && !attention(f)) return false;
    if (review && review !== "attention" && f.review.state !== review) return false;
    if (mine === "marked" && !validMark(f)) return false;
    if (mine === "unmarked" && validMark(f)) return false;
    if (q) {
      const hay = [f.id, f.title, f.statement, f.topics.join(" "), JSON.stringify(f.value ?? "")].join(" ").toLocaleLowerCase("sv");
      if (!q.split(/\s+/).every((t) => hay.includes(t))) return false;
    }
    return true;
  });
}

function renderList() {
  const list = filtered();
  $("count").textContent = `${list.length} av ${D.facts.length} uppgifter`;
  $("facts").replaceChildren(...list.map((f) => h("li", {},
    h("a", { href: `#uppgift/${encodeURIComponent(f.id)}`, "aria-current": current === f.id ? "true" : null, "data-id": f.id },
      h("span", { class: "fid" }, f.id), h("span", { class: "ftitle" }, f.title), chips(f)))));
  const n = D.facts.filter((f) => validMark(f)).length;
  $("progress").textContent = `${n} av ${D.facts.length} markerade`;
}

const basisLabel = (b) => (D.labels.basis || {})[b] || (b === "synthesis" ? "Sammanställd ur flera källhänvisningar" : "Står i källan");

/** Inline Markdown: **fet**, *kursiv* or _kursiv_ and `kod`. Everything else stays text. */
function inline(text) {
  const out = [];
  const re = /(\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\s][^*]*?)\*|_([^_\s][^_]*?)_|`([^`]+)`)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[2] || m[3]) out.push(h("strong", {}, m[2] || m[3]));
    else if (m[4] || m[5]) out.push(h("em", {}, m[4] || m[5]));
    else out.push(h("code", {}, m[6]));
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const BULLET = /^\s*[-*+]\s+/, NUMBER = /^\s*\d+[.)]\s+/;

/** A limited, safe Markdown: paragraphs, bulleted and numbered lists, and the inline forms above. Built with
 *  h(), never innerHTML, so the strict Content-Security-Policy stays and no text can become markup. */
function markdown(text) {
  return text.split(/\n\s*\n/).map((block) => {
    const lines = block.split("\n").filter((l) => l.trim());
    const kind = lines.length && lines.every((l, i) => BULLET.test(l) || (i > 0 && /^\s+\S/.test(l))) ? "ul"
      : lines.length && NUMBER.test(lines[0]) && lines.every((l) => NUMBER.test(l) || /^\s+\S/.test(l)) ? "ol" : null;
    if (!kind) return h("p", {}, inline(lines.map((l) => l.trim()).join(" ")));
    const items = [];
    for (const l of lines) {
      const marker = kind === "ul" ? BULLET : NUMBER;
      if (marker.test(l)) items.push(l.replace(marker, ""));
      else items[items.length - 1] += " " + l.trim();  // continuation line
    }
    return h(kind, {}, items.map((it) => h("li", {}, inline(it))));
  });
}

function row(label, ...value) { return h("tr", {}, h("th", {}, label), h("td", {}, ...value)); }

function valueTable(v) {
  if (v == null) return null;
  if (typeof v !== "object" || Array.isArray(v)) return h("pre", {}, JSON.stringify(v, null, 2));
  return h("table", {}, Object.entries(v).map(([k, x]) => row(k, typeof x === "object" ? JSON.stringify(x) : String(x))));
}

function renderDetail(id) {
  const f = factsById[id];
  const box = $("detail");
  if (!f) {
    box.replaceChildren(h("p", { class: "empty" }, id ? `Okänt uppgifts-ID: ${id}` : "Välj en uppgift i listan."));
    return;
  }
  const L = D.labels;
  const src = Object.fromEntries(D.sources.map((s) => [s.id, s]));
  const v = validity(f.valid_from, f.valid_to, today);
  const notices = [];
  if (f.review.needs_rereview) notices.push(h("p", { class: "notice" }, L.review.needs_rereview + "."));
  if (recheck(f)) notices.push(h("p", { class: "notice" }, `${L.needs_recheck} (${f.review_by_effective}).`));
  if (v === "expired" || v === "not_yet_valid") notices.push(h("p", { class: "notice" }, `${L.validity[v]} (${f.valid_from || "…"}–${f.valid_to || "…"}).`));
  const stale = staleMark(f);
  if (stale) notices.push(h("p", { class: "notice bad" },
    `Din markering ${L.verdict[stale.verdict]} gällde en tidigare version av uppgiften och räknas inte. Granska den igen.`));

  const mark = validMark(f) || { comment: stale ? stale.comment : "" };
  const comment = h("textarea", { id: "comment", placeholder: "Kommentar (frivillig för Stämmer, gärna för Fel och Oklart)" }, mark.comment || "");
  comment.addEventListener("change", () => { if (validMark(f)) setMark(f, { comment: comment.value }); });
  const buttons = ["correct", "wrong", "unclear"].map((verdict) => h("button", {
    type: "button", "data-verdict": verdict, "aria-pressed": mark.verdict === verdict ? "true" : "false",
    onclick: () => setMark(f, { verdict, comment: comment.value }),
  }, L.verdict[verdict]));

  const parts = [
    h("p", { class: "fid" }, `${f.id} · ${(D.package.fact_types[f.type] || {}).label || f.type} · ${f.topics.join(", ")}`),
    h("h2", {}, f.title),
    chips(f),
    ...notices,
    h("div", { class: "statement" }, markdown(f.statement)),
    f.value != null ? [h("h3", {}, "Strukturerat värde"), valueTable(f.value)] : null,

    h("h3", {}, "Källor"),
    f.citations.length ? f.citations.map((c) => {
      const s = src[c.source] || {};
      return h("div", { class: "cite" },
        h("div", {}, h("strong", {}, s.publisher || c.source), ": ", s.url ? h("a", { href: s.url, target: "_blank", rel: "noopener" }, s.title || s.url) : s.title),
        h("div", { class: "fid" }, `${c.source} · ${LOCATOR[c.locator.kind] || c.locator.kind} ${c.locator.value}`
          + (s.edition ? ` · ${s.edition}` : "") + (s.accessed_on ? ` · läst ${s.accessed_on}` : "")),
        c.quote ? h("q", {}, c.quote) : null);
    }) : h("p", { class: "notice bad" }, "Uppgiften har ingen källhänvisning."),

    h("h3", {}, "Kontroll och granskning"),
    h("table", {},
      row("Status", L.status[f.status]),
      row("Källkontroll", `${CHECK[f.check.status]} – ${BY[f.check.checked_by]} ${f.check.checked_on}` + (f.check.method ? ` (${f.check.method})` : "")),
      row("Grund", basisLabel(f.check.basis || "direct")),
      f.check.note ? row("Anteckning", f.check.note) : null,
      f.observed_on ? row(D.labels.observed_on || "Beskriver läget den", f.observed_on) : null,
      row("Mänsklig granskning", L.review[f.review.state]),
      row("Granskas igen senast", f.review_by_effective || "ej angivet"),
      row("Giltighet", L.validity[v] + (f.valid_from || f.valid_to ? ` (${f.valid_from || "…"}–${f.valid_to || "…"})` : "")),
      row("Fingeravtryck", h("code", {}, f.fingerprint))),

    h("h3", {}, `Verifieringshistorik (${f.review.history.length})`),
    f.review.history.length ? h("table", {}, f.review.history.slice().reverse().map((r) =>
      row(`${r.reviewed_at.slice(0, 10)} ${r.reviewer}`, `${L.verdict[r.verdict]}`
        + (r.concerns_current_version ? " – aktuell version" : " – tidigare version") + (r.comment ? `: ${r.comment}` : ""))))
      : h("p", { class: "empty" }, "Ingen mänsklig granskning ännu."),

    f.open_questions.length ? [h("h3", {}, "Öppna frågor"), D.open_questions.filter((q) => f.open_questions.includes(q.id)).map((q) =>
      h("p", { class: "notice" }, h("span", { class: "fid" }, `${q.id} · ${q.status}`), h("br"), q.question, q.note ? h("br") : null, q.note || null))] : null,
    f.conflicts.length ? [h("h3", {}, "Källkonflikter"), D.conflicts.filter((c) => f.conflicts.includes(c.id)).map((c) =>
      h("div", { class: "notice bad" }, h("strong", {}, c.subject), h("ul", {}, c.observations.map((o) =>
        h("li", {}, `${o.source}${o.locator ? ` (${LOCATOR[o.locator.kind] || ""} ${o.locator.value})` : ""}: ${o.value}`))),
      `Läge: ${c.resolution.status}` + (c.resolution.explanation ? ` – ${c.resolution.explanation}` : "")))] : null,

    h("h3", {}, "Din bedömning"),
    h("div", { class: "marks" }, buttons),
    comment,
  ];
  box.replaceChildren(...parts.flat(2).filter((x) => x != null && x !== false));
}

function setMark(f, patch) {
  const prev = validMark(f) || {};
  marks[f.id] = { ...prev, ...patch, fingerprint: f.fingerprint, reviewed_at: new Date().toISOString().slice(0, 19) };
  store.set(marksKey, marks);
  renderList();
  renderDetail(f.id);
}

function exportPayload() {
  const reviewer = $("reviewer").value.trim();
  if (!reviewer) { say("Skriv ditt namn som granskare innan du exporterar."); $("reviewer").focus(); return null; }
  const items = D.facts.map((f) => [f, validMark(f)]).filter(([, m]) => m).map(([f, m]) => ({
    fact_id: f.id, fingerprint: f.fingerprint, verdict: m.verdict, comment: (m.comment || "").trim(), reviewed_at: m.reviewed_at }));
  if (!items.length) { say("Det finns inga markeringar att exportera."); return null; }
  return { format: "knowledge-review-export", format_version: "1.0", package_id: D.package.id, release_id: D.release_id,
    reviewer, exported_at: new Date().toISOString().slice(0, 19), items };
}

function say(text) { $("msg").textContent = text; }

function download() {
  const p = exportPayload();
  if (!p) return;
  const blob = new Blob([JSON.stringify(p, null, 2)], { type: "application/json" });
  const a = h("a", { href: URL.createObjectURL(blob), download: `granskning-${D.package.id}-${p.exported_at.slice(0, 10)}.json` });
  document.body.append(a); a.click(); a.remove();
  say(`${p.items.length} bedömningar exporterade. Läs in dem med: kp review import <fil>  (torrkörning), sedan --apply.`);
}

async function copy() {
  const p = exportPayload();
  if (!p) return;
  try { await navigator.clipboard.writeText(JSON.stringify(p, null, 2)); say(`${p.items.length} bedömningar kopierade.`); }
  catch { say("Kunde inte kopiera – använd Exportera."); }
}

async function loadMarks(file) {
  try {
    const p = JSON.parse(await file.text());
    if (p.format !== "knowledge-review-export" || p.package_id !== D.package.id) throw new Error("filen gäller inte det här paketet");
    let added = 0, stale = 0;
    for (const it of p.items) {
      const f = factsById[it.fact_id];
      if (!f) continue;
      if (it.fingerprint !== f.fingerprint) { stale++; continue; }
      const cur = validMark(f);
      if (!cur || cur.reviewed_at < it.reviewed_at) { marks[f.id] = { verdict: it.verdict, comment: it.comment || "", fingerprint: it.fingerprint, reviewed_at: it.reviewed_at }; added++; }
    }
    store.set(marksKey, marks);
    if (!$("reviewer").value && p.reviewer) { $("reviewer").value = p.reviewer; store.set("kp-reviewer", p.reviewer); }
    say(`${added} markeringar inlästa` + (stale ? `, ${stale} gällde en äldre version och lästes inte in` : "") + ".");
    route();
  } catch (e) { say(`Kunde inte läsa filen: ${e.message}`); }
}

function route() {
  const m = location.hash.match(/^#uppgift\/(.+)$/);
  current = m ? decodeURIComponent(m[1]) : null;
  renderList();
  renderDetail(current);
}

async function main() {
  const url = params.get("export") || "export.json";
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    D = await res.json();
    if (D.format !== "knowledge-package-export" || String(D.format_version).split(".")[0] !== "1") throw new Error("ingen kompatibel kunskapspaketexport");
  } catch (e) {
    $("detail").replaceChildren(h("p", { class: "notice bad" }, `Kunde inte läsa exporten (${url}): ${e.message}. Kör kp build och starta med kp review-web.`));
    return;
  }
  today = /^\d{4}-\d{2}-\d{2}$/.test(params.get("idag") || "") ? params.get("idag") : todayIn(D.package.timezone);
  factsById = Object.fromEntries(D.facts.map((f) => [f.id, f]));
  marksKey = `kp-review:${D.package.id}`;
  marks = store.get(marksKey, {});

  document.title = `Granskning – ${D.package.title}`;
  $("title").textContent = D.package.title;
  $("release").textContent = D.release_id;
  $("built").textContent = D.built_at.slice(0, 16).replace("T", " ");
  $("today").textContent = today;
  for (const t of D.package.topics || []) $("topic").append(h("option", { value: t.id }, t.label));
  for (const s of Object.keys(D.labels.status)) if (D.facts.some((f) => f.status === s)) $("status").append(h("option", { value: s }, D.labels.status[s]));
  $("reviewer").value = store.get("kp-reviewer", "");
  $("reviewer").addEventListener("change", () => store.set("kp-reviewer", $("reviewer").value.trim()));
  for (const id of ["q", "topic", "status", "review", "mine"]) $(id).addEventListener("input", renderList);
  $("filters").addEventListener("submit", (e) => e.preventDefault());
  $("export").addEventListener("click", download);
  $("copy").addEventListener("click", copy);
  $("load").addEventListener("change", (e) => e.target.files[0] && loadMarks(e.target.files[0]));
  $("clear").addEventListener("click", () => {
    if (!confirm("Ta bort alla dina markeringar för det här paketet i den här webbläsaren?")) return;
    marks = {}; store.set(marksKey, marks); route(); say("Markeringarna är borttagna.");
  });
  window.addEventListener("hashchange", route);
  route();
}

main();
