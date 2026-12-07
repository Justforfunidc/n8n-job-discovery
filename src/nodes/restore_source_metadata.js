// n8n Code node "Restore Source Metadata" (mode: run once for each item) — v2
// Restores e-mail metadata (paired item, verified in exec 70) and the job URL from the
// LLM's job_ref. The ref is validated against the e-mail's own reference map; URLs are
// never taken from the LLM and never assigned by position.

const source = $('Clean & Extract Job Alerts').item.json;
const job = $json.job || {};
const refs = source.job_refs || [];
const byRef = {};
for (const r of refs) byRef[r.ref] = r;

let siblings = [];
try {
  siblings = $('Basic LLM Chain').item.json.output?.jobs || [];
} catch (e) {
  siblings = [];
}

function normalize(s) {
  return String(s || "")
    .replace(/&amp;/g, "&")
    .normalize("NFKC").toLowerCase()
    .replace(/\.{2,}|…/g, " ")
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

function normRef(v) {
  const m = String(v || "").match(/JOB_REF_\d{3}/);
  return m ? m[0] : null;
}

// A reference belongs to the vacancy if its window (text between the previous marker and this
// one, normalized line by line) contains the title as a whole line, and the company name occurs
// in that window or in the first lines after the marker.
// Gender markers are often rewritten by the LLM ("(m/w/d)" -> "(w/m/d)"), so ignore them.
function noGender(s) {
  return s.replace(/(^| )(all genders|gn|div|[mwfdxi])( (div|[mwfdxi])){0,3}(?= |$)/g, " ")
    .replace(/\s+/g, " ").trim();
}
const title = noGender(normalize(job.title));
const company = normalize(job.company);
function isTitleLine(line) {
  const l = noGender(line);
  return l === title || (Math.min(l.length, title.length) >= 20 && (l.startsWith(title) || title.startsWith(l)));
}
// The company must belong to the SAME vacancy block as the title: it has to appear after the last
// matching title line of the window, or after the marker but before the title appears again.
// (Fix: with two consecutive vacancies of identical title, the after-marker lines of the first ref
// contained the second vacancy's company, so a wrong LLM ref could pass this check.)
function titleIn(r) {
  if (title.length < 4) return false;
  const before = (r.context || "").split("\n");
  let t = -1;
  for (let i = before.length - 1; i >= 0; i--) if (isTitleLine(before[i])) { t = i; break; }
  if (t < 0) return false;
  if (!company) return true;
  const after = [];
  for (const l of (r.context_after || "").split("\n")) { if (isTitleLine(l)) break; after.push(l); }
  return before.slice(t).concat(after).join("\n").includes(company.slice(0, 20));
}

const ref = normRef(job.job_ref);
const refUses = ref ? siblings.filter(j => normRef(j.job_ref) === ref).length : 0;

let association;
let entry = null;
if (!ref) association = "no_ref";
else if (!byRef[ref]) association = "invalid_ref";
else if (refUses > 1) association = "ambiguous_ref";
else if (!titleIn(byRef[ref])) association = "title_mismatch";
else { association = "matched"; entry = byRef[ref]; }

// Deterministic recovery: the title occurs in exactly one reference window.
if (!entry) {
  const candidates = refs.filter(titleIn);
  if (candidates.length === 1) {
    entry = candidates[0];
    association = `recovered_by_title (${association})`;
  } else if (candidates.length > 1) {
    association = `ambiguous_title (${association})`;
  }
}

const jobUrl = entry && entry.job_url ? entry.job_url : null;

return {
  json: {
    ...job,
    platform: source.platform,
    email_id: source.email_id,
    email_subject: source.subject,
    email_date: source.date,
    gmail_url: source.gmail_url,
    job_ref: entry ? entry.ref : null,
    ref_association: association,
    platform_job_id: entry ? entry.platform_job_id : null,
    job_url: jobUrl,
    url_status: jobUrl ? "verified_id" : (entry ? "no_public_url" : "unassociated"),
    job_link: jobUrl || source.gmail_url,
    application_status: "new"
  }
};
