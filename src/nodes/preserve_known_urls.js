// n8n Code node "Preserve Known URLs" (run once for all items) — Job Alert v2
// Input: rows from "Read Existing Jobs" (Sheets read, execute once, always output data).
// Jobs: from "Sort by relevance" (best score first).
// For each job:
//   1. KNOWN (certain): same canonical URL / LinkedIn or Indeed job ID, or same normalized
//      title + company + city (shortened "…" titles matched by prefix). The existing row is written back
//      unchanged (only an empty job_url is filled) -> no new row, nothing overwritten. Not reported.
//   2. POSSIBLE DUPLICATE (uncertain, only vs rows that already have an application status): overlapping
//      company words + same/similar title. Added as a new row (never discarded), marked in `reason`,
//      reported separately.
//   3. NEW: added and reported.
// Duplicates within the same run are dropped (the higher-scored job wins).
// Output fields used by the report: is_new, possible_duplicate_of.

const CANONICAL = /^https:\/\/(www\.linkedin\.com\/jobs\/view\/(\d+)\/|de\.indeed\.com\/viewjob\?jk=([0-9a-f]{16}))$/;
const str = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const norm = (s) => str(s).normalize('NFKC').toLowerCase();
const normTitle = (s) => norm(s)
  .replace(/\((?:\s*(?:[mwfdxi]|div|gn|all genders)\s*[\/|,]?)+\)/g, ' ')
  .replace(/\(\s*\d{4,}\s*\)/g, ' ')
  .replace(/[*:_]in\b/g, '')
  .replace(/(\.{2,}|…)\s*$/, '')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
const normCompany = (s) => norm(s)
  .replace(/\([^)]*\)/g, ' ')
  .replace(/\b(gmbh|mbh|ag|se|kg|kgaa|co|ug|ohg|gbr|e\.?\s?v\.?|inc|ltd|llc|gruppe|group|haftungsbeschr(ä|ae)nkt|germany|deutschland)\b/g, ' ')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
const city = (s) => norm(s).split(/[,(]/)[0].replace(/metropolitan area|und umgebung|region/g, '').replace(/[^\p{L}]+/gu, ' ').trim();
const truncated = (s) => /(\.{2,}|…)\s*$/.test(str(s));
const STOP = new Set(['werkstudent', 'werkstudentin', 'working', 'student', 'praktikant', 'praktikantin', 'und', 'im', 'in',
  'der', 'die', 'das', 'den', 'fur', 'für', 'bereich', 'berlin', 'mit', 'als', 'schwerpunkt', 'the', 'and', 'of']);
const stems = (t) => new Set(t.split(' ').filter((w) => w.length > 1 && !STOP.has(w)).map((w) => w.slice(0, 5)));
function similar(a, b) {
  if (!a || !b) return false;
  if (a === b || a.includes(b) || b.includes(a)) return true;
  const A = stems(a), B = stems(b);
  const inter = [...A].filter((x) => B.has(x)).length;
  return inter / Math.max(1, Math.min(A.size, B.size)) >= 0.6 && inter >= 2;
}
function urlIds(u) {
  const m = str(u).match(CANONICAL);
  return m ? [`url:${str(u)}`, m[2] ? `li:${m[2]}` : `indeed:${m[3]}`] : [];
}

// ---- index existing rows ----
const existing = $input.all().map((i) => i.json || {}).filter((r) => str(r.job_key));
const byId = new Map(), byTcl = new Map();
for (const r of existing) {
  for (const id of urlIds(r.job_url)) if (!byId.has(id)) byId.set(id, r);
  const k = `${normTitle(r.title)}|${normCompany(r.company)}|${city(r.location)}`;
  if (!byTcl.has(k)) byTcl.set(k, r);
}
const applied = existing.filter((r) => str(r.application_status) && str(r.application_status) !== 'duplicate');

function findKnown(j) {
  for (const id of urlIds(j.job_url)) if (byId.has(id)) return byId.get(id);
  const t = normTitle(j.title), co = normCompany(j.company), c = city(j.location);
  const exact = byTcl.get(`${t}|${co}|${c}`);
  if (exact) return exact;
  // shortened titles (e.g. Stepstone "…"): prefix match with same company + city
  // (either side truncated; the shorter normalized title must have >= 20 characters)
  for (const r of existing) {
    if (!(truncated(j.title) || truncated(r.title))) continue;
    if (normCompany(r.company) !== co || city(r.location) !== c) continue;
    const rt = normTitle(r.title);
    if (Math.min(t.length, rt.length) >= 20 && (rt.startsWith(t) || t.startsWith(rt))) return r;
  }
  return null;
}
function findPossible(j) {
  const t = normTitle(j.title);
  const co = new Set(normCompany(j.company).split(' ').filter((w) => w.length > 2));
  return applied.find((r) => normCompany(r.company).split(' ').some((w) => w.length > 2 && co.has(w)) && similar(t, normTitle(r.title)));
}

// ---- process jobs (best score first) ----
const out = [];
const seenIds = new Set();
for (const item of $('Sort by relevance').all()) {
  const job = { ...item.json };
  const ids = [...urlIds(job.job_url), `tcl:${normTitle(job.title)}|${normCompany(job.company)}|${city(job.location)}`];
  if (ids.some((id) => seenIds.has(id))) continue;          // duplicate within this run
  ids.forEach((id) => seenIds.add(id));

  const known = findKnown(job);
  if (known) {
    // existing row: write back its own values (nothing overwritten); only fill an empty job_url
    if (!str(known.job_url) && CANONICAL.test(str(job.job_url))) {
      const row = { ...known, job_url: job.job_url, is_new: false };
      delete row.row_number;
      out.push({ json: row });
    }
    continue;
  }
  const possible = findPossible(job);
  if (possible) {
    job.possible_duplicate_of = `${str(possible.title)} – ${str(possible.company)} (Status: ${str(possible.application_status)})`;
    job.reason = `[Mögliches Duplikat von: ${job.possible_duplicate_of}] ${str(job.reason)}`;
  }
  job.is_new = true;
  out.push({ json: job });
}
return out;
