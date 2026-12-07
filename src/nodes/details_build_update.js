// n8n Code node "Build Update" (run once for each item) — Job Details Enrichment
// Produces ONLY the fields to update (auto-mapped Sheets update writes nothing else):
//   job_check (page result), job_availability (application availability), job_checked_at,
//   notes (existing notes kept, note appended on change), job_details (only for public descriptions),
//   weekly_hours (only if the cell was empty), job_url (only for a verified 1:1 backfill into an empty cell).
// application_status, cover_letter, cv_version and all other columns are never touched.

const p = $('Parse Page').item.json;
const out = ($json && $json.output) || null;   // DeepSeek extraction (public descriptions only)
const nowIso = new Date().toISOString();
const check = p.check_status;

const list = (a) => (Array.isArray(a) && a.length ? a.map((x) => `- ${String(x).trim()}`).join('\n') : '');
let details = '';
if (check === 'description_public' && out) {
  details = [
    out.responsibilities?.length ? `Aufgaben:\n${list(out.responsibilities)}` : '',
    out.requirements?.length ? `Anforderungen:\n${list(out.requirements)}` : '',
    out.working_hours ? `Arbeitszeit: ${out.working_hours}` : '',
    out.employment_type ? `Anstellungsart: ${out.employment_type}` : '',
    (out.location || p.page_meta?.location) ? `Ort: ${out.location || p.page_meta.location}` : '',
    out.start_date ? `Start: ${out.start_date}` : '',
    out.application_deadline ? `Bewerbungsfrist: ${out.application_deadline}` : '',
    out.application_instructions ? `Bewerbung: ${out.application_instructions}` : '',
    p.page_meta?.apply_channel ? `Bewerbungsweg laut Seite: ${p.page_meta.apply_channel}` : '',
    out.requested_documents?.length ? `Angeforderte Unterlagen: ${out.requested_documents.join(', ')}` : '',
    `Quelle: ${p.platform}, öffentliche Seite geprüft ${nowIso.slice(0, 10)} (Verfügbarkeit: ${p.availability})`,
  ].filter(Boolean).join('\n\n').slice(0, 45000);
}

const advice = {
  access_restricted: ' -> manual review (page requires login/check)',
  rate_limited: ' -> retry later',
  unreachable: ' -> retry later',
  unknown_layout: ' -> manual review (page layout not recognised)',
  expired: p.application_status ? ' -> applications closed; do not submit' : ' -> applications closed',
  removed: ' -> page removed; availability unknown, verify manually',
  description_public: p.availability === 'open_indicated'
    ? ' -> apply button shown (indication, not a guarantee)' : ' -> no apply indication; verify before submitting',
}[check] || '';
const parts = [];
if (check !== p.previous_check) {
  parts.push(`job_check=${check} availability=${p.availability} ${nowIso.slice(0, 16)}${p.http_status ? ` (HTTP ${p.http_status})` : ''}${advice}`);
}

const item = { job_key: p.job_key, job_check: check, job_availability: p.availability, job_checked_at: nowIso };

if (p.url_backfill) {
  if (p.url_verified && ['description_public', 'expired'].includes(check)) {
    item.job_url = p.job_url;
    parts.push(`job_url backfilled ${nowIso.slice(0, 10)} (page title and company matched)`);
  } else if (['description_public', 'expired', 'unknown_layout', 'access_restricted'].includes(check)) {
    parts.push(`url_backfill_rejected ${nowIso.slice(0, 10)} (page could not be matched to this row)`);
  }                                        // rate_limited / unreachable: retried later, nothing noted
}

if (p.url_backfill && !item.job_url) {
  // The page may belong to another vacancy: record nothing about it on this row except the note.
  delete item.job_check; delete item.job_availability; delete item.job_checked_at;
  parts.splice(0, parts.length - (parts.length && /url_backfill_rejected/.test(parts[parts.length - 1]) ? 1 : 0));
}
item.notes = [p.existing_notes, ...parts].filter(Boolean).join(' | ');
if (details && (!p.url_backfill || item.job_url)) item.job_details = details;
if (p.application_email && !p.existing_application_email && check === 'description_public' && (!p.url_backfill || item.job_url)) {
  item.application_email = p.application_email;
  item.application_email_source = `public job page ${p.job_url} (${nowIso.slice(0, 10)})`;
} else if (p.application_email_candidates > 1 && !p.existing_application_email) {
  parts.push('several e-mail addresses on the job page -> enter application_email manually if applying by e-mail');
}
if (!p.existing_weekly_hours && check === 'description_public' && out && out.working_hours && (!p.url_backfill || item.job_url)) {
  item.weekly_hours = out.working_hours;
}

return { json: item };
