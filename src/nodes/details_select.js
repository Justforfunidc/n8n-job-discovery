// n8n Code node "Select For Check" (run once for all items) — Job Details Enrichment
// Picks rows with a verified canonical job URL whose availability/details need (re)checking.

const LIMIT = 20;            // build script sets 5 for the test variant
const TEST_ROWS = [];        // test variant only: extra rows not in the sheet [{ job_key, job_url, title }]
const URL_BACKFILL = [];     // build-time: [{ job_key, job_url }] verified 1:1 associations from earlier Job Alert v2 runs
const CANONICAL = /^https:\/\/(www\.linkedin\.com\/jobs\/view\/\d+\/|de\.indeed\.com\/viewjob\?jk=[0-9a-f]{16})$/;
const RETRY_HOURS = 24;      // rate_limited / unreachable / unknown_layout
const RECHECK_DAYS = 7;      // re-verify active and access_restricted vacancies weekly
const OPEN_STATUSES = ['', 'needs_review', 'awaiting_approval'];

const str = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const now = Date.now();
const rows = $input.all().map((i) => ({ ...i.json }));
const byKey = Object.fromEntries(rows.map((r) => [str(r.job_key), r]));
for (const b of URL_BACKFILL) {                     // only rows whose job_url cell is still empty
  const r = byKey[b.job_key];
  if (r && !str(r.job_url)) { r.job_url_override = b.job_url; r.url_backfill = true; }
}
for (const t of TEST_ROWS) {
  if (byKey[t.job_key]) { if (!str(byKey[t.job_key].job_url)) { byKey[t.job_key].job_url_override = t.job_url; byKey[t.job_key].url_backfill = true; } }
  else rows.push({ job_key: t.job_key, job_url_override: t.job_url, title: t.title || '', test_only: true });
}

function due(r) {
  const check = str(r.job_check);
  const age = (now - (Date.parse(r.job_checked_at) || 0)) / 3600000;
  if (r.url_backfill && /url_backfill_rejected/.test(str(r.notes))) {   // tried once, page did not match
    r.url_backfill = false; r.job_url_override = undefined; return false;
  }
  if (!check || r.url_backfill) return true;           // never checked, or URL still to be saved
  if (['expired', 'removed'].includes(check)) return false;
  if (['rate_limited', 'unreachable', 'unknown_layout'].includes(check)) return age >= RETRY_HOURS;
  return age >= RECHECK_DAYS * 24;
}

const picked = rows
  .filter((r) => str(r.job_key) && CANONICAL.test(str(r.job_url_override || r.job_url)))
  .filter((r) => OPEN_STATUSES.includes(str(r.application_status)))
  .filter(due)
  .sort((a, b) => (str(b.application_status) ? 1 : 0) - (str(a.application_status) ? 1 : 0) ||
                  (Number(b.relevance_score) || 0) - (Number(a.relevance_score) || 0))
  .slice(0, LIMIT);

return picked.map((r) => {
  const url = str(r.job_url_override || r.job_url);
  return { json: {
    job_key: str(r.job_key), job_url: url, platform: url.includes('linkedin.com') ? 'LinkedIn' : 'Indeed',
    title: str(r.title), company: str(r.company), application_status: str(r.application_status),
    existing_notes: str(r.notes), existing_weekly_hours: str(r.weekly_hours), previous_check: str(r.job_check),
    test_only: Boolean(r.test_only), url_backfill: Boolean(r.url_backfill), location: str(r.location),
    existing_application_email: str(r.application_email),
  } };
});
