// n8n Code node "Select Jobs" (run once for all items) — Job Application Preparation
// Input: all rows of the Jobs sheet. Output: up to LIMIT jobs to prepare (ready=true, best score first)
// plus cross-platform duplicates (ready=false, duplicate_of set; flagged without an LLM call).
// User statuses are never overwritten and a job is never prepared twice.

const LIMIT = 40;            // build script sets 3 for the test variant
const MAX_AGE_DAYS = 21;     // older alerts: availability uncertain
const LEGACY_LETTER_FP = {}; // job_key -> fingerprint of letters saved before fingerprints existed (build-time)
const CANONICAL = /^https:\/\/(www\.linkedin\.com\/jobs\/view\/(\d+)\/|de\.indeed\.com\/viewjob\?jk=([0-9a-f]{16}))$/;

const str = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const now = Date.now();

// Letter fingerprint (FNV-1a 32 over UTF-16 units + length); same function in Assemble Package.
function letterFp(s) {
  const t = String(s || '').replace(/\r\n/g, '\n').trim();
  let h = 0x811c9dc5;
  for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return `${h.toString(16).padStart(8, '0')}-${t.length}`;
}

// ---- identity for cross-platform duplicate detection --------------------------------------------
const norm = (s) => str(s).normalize('NFKC').toLowerCase();
const normCompany = (s) => norm(s)
  .replace(/\([^)]*\)/g, ' ')                               // department suffixes, e.g. "Beispiel … GmbH (HR)"
  .replace(/\b(gmbh|mbh|ag|se|kg|kgaa|co|ug|ohg|gbr|e\.?\s?v\.?|inc|ltd|llc|haftungsbeschr(ä|ae)nkt|germany|deutschland)\b/g, ' ')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
const normTitle = (s) => norm(s)
  .replace(/\((?:\s*(?:[mwfdxi]|div|gn|all genders)\s*[\/|,]?)+\)/g, ' ')
  .replace(/\(\s*\d{4,}\s*\)/g, ' ')                       // reference numbers, e.g. "(123456)"
  .replace(/[*:_]in\b/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
const city = (s) => norm(s).split(/[,(]/)[0].replace(/metropolitan area|und umgebung|region/g, '').replace(/[^\p{L}]+/gu, ' ').trim();
function identities(r) {
  const ids = [];
  const m = str(r.job_url).match(CANONICAL);
  if (m) { ids.push(`url:${str(r.job_url)}`); ids.push(m[2] ? `li:${m[2]}` : `indeed:${m[3]}`); }
  const c = city(r.location), co = normCompany(r.company), ti = normTitle(r.title);
  if (c && co && ti) ids.push(`tcl:${ti}|${co}|${c}`);       // only with a known city (no ambiguous merges)
  return ids;
}
const taken = new Map();   // identity -> job_key of a row that already has an application status
const rows = $input.all().map((i) => i.json || {});
// Applications registered manually often have no city/URL: match them on normalized title + company
// (company tokens overlap), or title + location when the company is unknown.
const weak = [];
const tokens = (s) => new Set(normCompany(s).split(' ').filter((t) => t.length > 2));
const closedKeys = new Set();
for (const r of rows) {
  // a vacancy confirmed closed blocks other rows of the SAME vacancy (exact identity only)
  if (str(r.job_availability) === 'closed_confirmed' || ['expired', 'removed'].includes(str(r.job_check))) {
    closedKeys.add(str(r.job_key));
    for (const id of identities(r)) if (!taken.has(id)) taken.set(id, str(r.job_key));
  }
  if (str(r.application_status) && str(r.application_status) !== 'duplicate') {
    for (const id of identities(r)) if (!taken.has(id)) taken.set(id, str(r.job_key));
    if (!city(r.location) || !str(r.company)) {
      weak.push({ key: str(r.job_key), title: normTitle(r.title), company: tokens(r.company), loc: city(r.location) });
    }
  }
}
function weakMatch(r) {
  const ti = normTitle(r.title), co = tokens(r.company), c = city(r.location);
  return weak.find((w) => w.key !== str(r.job_key) && w.title && w.title === ti &&
    (w.company.size ? [...w.company].some((t) => co.has(t)) : (w.loc && w.loc === c)));
}

// ---- reassessment ------------------------------------------------------------------------------
// A SYSTEM-prepared, UNEDITED package that is still 'needs_review' only because information was missing
// becomes eligible again once Job Details Enrichment found the public description AFTER the preparation.
const INFO_FLAGS = ['no_verified_job_url', 'insufficient_description', 'llm_insufficient_information', 'availability_uncertain'];
const PUBLIC = ['description_public', 'active'];   // 'active' = value written before Session 4.6
function reassessable(r) {
  if (str(r.application_status) !== 'needs_review') return false;      // approved/submitted never
  if (!PUBLIC.includes(str(r.job_check)) || !str(r.job_details)) return false;
  const notes = str(r.notes);
  const prepared = [...notes.matchAll(/prepared (\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2})?)/g)].pop();
  if (!prepared) return false;                                          // not prepared by the system
  const fps = [...notes.matchAll(/letter_fp=([0-9a-f]{8}-\d+)/g)].map((m) => m[1]);
  const expected = fps.pop() || LEGACY_LETTER_FP[str(r.job_key)];
  if (!expected || letterFp(r.cover_letter) !== expected) return false; // letter edited manually
  const review = [...notes.matchAll(/review: ([a-z_, ]+)/g)].pop();
  const flags = review ? review[1].split(',').map((f) => f.trim()).filter(Boolean) : [];
  if (!flags.length || !flags.every((f) => INFO_FLAGS.includes(f))) return false;
  return str(r.job_checked_at) > prepared[1];
}

const seen = new Set();
const eligible = [];
const duplicates = [];
for (const r of rows) {
  const key = str(r.job_key);
  if (!key || seen.has(key)) continue;
  if (str(r.job_availability) === 'closed_confirmed' || ['expired', 'removed'].includes(str(r.job_check))) continue;
  const reassess = reassessable(r);
  if (str(r.application_status) && !reassess) continue;
  if ((str(r.cover_letter) || str(r.cv_version)) && !reassess) continue;
  if (str(r.recommendation).toLowerCase() === 'reject') continue;
  seen.add(key);
  const dup = reassess ? null : identities(r).map((id) => [id, taken.get(id)]).find(([, k]) => k && k !== key);
  if (dup) { duplicates.push({ r, of: dup[1], reason: closedKeys.has(dup[1]) ? 'closed_vacancy' : dup[0].split(':')[0] }); continue; }
  const w = reassess ? null : weakMatch(r);
  if (w) { duplicates.push({ r, of: w.key, reason: 'registered' }); continue; }
  eligible.push({ ...r, _reassess: reassess });
}

eligible.sort((a, b) =>
  (Number(b.relevance_score) || 0) - (Number(a.relevance_score) || 0) ||
  (Date.parse(b.email_date) || 0) - (Date.parse(a.email_date) || 0));

// In-run duplicates: the higher-ranked row wins.
const chosen = [];
for (const r of eligible) {
  if (chosen.length >= LIMIT) break;
  const ids = identities(r);
  const hit = ids.map((id) => [id, taken.get(id)]).find(([, k]) => k && k !== str(r.job_key));
  if (hit && !r._reassess) { duplicates.push({ r, of: hit[1], reason: hit[0].split(':')[0] }); continue; }
  for (const id of ids) if (!taken.has(id)) taken.set(id, str(r.job_key));
  chosen.push(r);
}

const out = chosen.map((r) => {
  const flags = [];
  const hasIdentity = Boolean(str(r.title) && str(r.company));
  if (!hasIdentity) flags.push('missing_identity');
  if (!CANONICAL.test(str(r.job_url))) flags.push('no_verified_job_url');
  const details = str(r.job_details);                           // verified public job page (enrichment)
  if (Math.max(str(r.description).length, details.length) < 80) flags.push('insufficient_description');
  const sent = Date.parse(r.email_date);
  const openIndicated = str(r.job_availability) === 'open_indicated' && (now - (Date.parse(r.job_checked_at) || 0)) / 86400000 <= 7;
  if (!openIndicated && (!sent || (now - sent) / 86400000 > MAX_AGE_DAYS)) flags.push('availability_uncertain');

  // Document requirements stated in the ad (decided locally; documents never go to DeepSeek).
  // A document counts as required only if the ad names it with a request word close by (±60 chars).
  const ad = `${str(r.title)}. ${str(r.description)}\n${details}`;
  const REQUEST = /(send|schick|übermittel|uebermittel|beif(ü|ue)g|beileg|einreich|anh(ä|ae)ng|hochlad|upload|attach|include|submit|vorleg|nachweis|unterlagen|documents|required|erforderlich|ben(ö|oe)tig)/i;
  const requested = (doc) => {
    const g = new RegExp(doc.source, 'gi');
    for (const m of ad.matchAll(g)) {
      if (REQUEST.test(ad.slice(Math.max(0, m.index - 60), m.index + m[0].length + 60))) return true;
    }
    return false;
  };
  const docRequirements = {
    zeugnisse: requested(/arbeitszeugnis|zeugnisse|reference letters|references\b/i) ||
               /vollst(ä|ae)ndige[nr]?\s+(bewerbungs)?unterlagen|complete application documents/i.test(ad),
    enrollment: requested(/immatrikulations|studienbescheinigung|enrol+ment certificate|proof of enrol/i),
    transcript: requested(/notenspiegel|leistungs(ü|ue)bersicht|transcript of records|\btranscript\b/i),
    certificates: requested(/zertifikate|certificates\b/i) && !requested(/arbeitszeugnis/i),
    cover_letter_optional: /ohne anschreiben|kein anschreiben|anschreiben (ist )?nicht (erforderlich|notwendig)|no cover letter/i.test(ad),
  };

  // Only job-ad data goes to DeepSeek (no ids, links or personal data).
  const promptInput = [
    `Titel: ${str(r.title) || 'unbekannt'}`,
    `Unternehmen: ${str(r.company) || 'unbekannt'}`,
    `Ort: ${str(r.location) || 'unbekannt'}`,
    `Anstellungsart: ${str(r.employment_type) || 'unbekannt'}`,
    `Wochenstunden: ${str(r.weekly_hours) || 'unbekannt'}`,
    `Remote: ${str(r.remote_status) || 'unbekannt'}`,
    `Kategorie: ${str(r.category) || 'unbekannt'}`,
    `Beschreibung: ${str(r.description) || 'keine Beschreibung vorhanden'}`,
    details ? `\nVerifizierte Stellenanzeige (öffentliche Seite):\n${details.slice(0, 6000)}` : '',
  ].join('\n');

  return { json: {
    job_key: str(r.job_key), title: str(r.title), company: str(r.company), location: str(r.location),
    platform: str(r.platform), relevance_score: Number(r.relevance_score) || 0,
    job_url: str(r.job_url), gmail_url: str(r.gmail_url), existing_notes: str(r.notes),
    has_identity: hasIdentity, ready: hasIdentity, review_flags: flags, prompt_input: promptInput,
    doc_requirements: docRequirements, reassessment: r._reassess,
  } };
});

for (const d of duplicates) {
  out.push({ json: {
    job_key: str(d.r.job_key), title: str(d.r.title), company: str(d.r.company), existing_notes: str(d.r.notes),
    has_identity: true, ready: false, duplicate_of: d.of, duplicate_reason: d.reason,
    review_flags: [`duplicate_of_${d.reason}`],
  } });
}
return out;
