// Tests for Job Details Enrichment and reassessment eligibility (synthetic data only).
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const N = path.join(__dirname, '..', '..', 'src', 'nodes');
const PARSE = fs.readFileSync(path.join(N, 'details_parse.js'), 'utf8');
const BUILD = fs.readFileSync(path.join(N, 'details_build_update.js'), 'utf8');
const SELECT = fs.readFileSync(path.join(N, 'details_select.js'), 'utf8');
const APP_SELECT = fs.readFileSync(path.join(N, 'app_select_jobs.js'), 'utf8');
function fp(s) {
  const t = String(s).replace(/\r\n/g, '\n').trim(); let h = 0x811c9dc5;
  for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return `${h.toString(16).padStart(8, '0')}-${t.length}`;
}

const src = { job_key: 'k', job_url: 'https://www.linkedin.com/jobs/view/4123456789/', platform: 'LinkedIn', title: 'T', company: 'C',
  application_status: 'needs_review', existing_notes: 'Anruf Montag', existing_weekly_hours: '', previous_check: '' };
const parse = (resp, s = src) => new Function('$', '$json', 'URL', PARSE)(() => ({ item: { json: s } }), resp, undefined).json;
const desc = '<div class="show-more-less-html__markup">' + '<p>Aufgaben: Support für Anwender.</p>'.repeat(12) + '</div>';

test('parse: active / expired / removed / restricted / rate limited / unreachable / unknown', () => {
  assert.strictEqual(parse({ statusCode: 200, data: desc }).check_status, 'description_public');
  assert.strictEqual(parse({ statusCode: 200, data: desc + 'No longer accepting applications' }).check_status, 'expired');
  assert.strictEqual(parse({ statusCode: 404, data: '' }).check_status, 'removed');
  assert.strictEqual(parse({ statusCode: 401, data: '<title>Authenticating...</title>' }).check_status, 'access_restricted');
  assert.strictEqual(parse({ statusCode: 200, data: '<div>Please solve the captcha</div>' }).check_status, 'access_restricted');
  assert.strictEqual(parse({ statusCode: 429, data: '' }).check_status, 'rate_limited');
  assert.strictEqual(parse({ error: { message: 'ETIMEDOUT' } }).check_status, 'unreachable');
  assert.strictEqual(parse({ statusCode: 200, data: '<html>nothing here</html>' }).check_status, 'unknown_layout');
  assert.ok(!('data' in parse({ statusCode: 200, data: desc })));   // page HTML is not passed on
});

const build = (p, out) => new Function('$', '$json', 'URL', BUILD)(() => ({ item: { json: p } }), out ? { output: out } : p, undefined).json;

test('build update: only allowed fields; notes kept; details only when active; weekly_hours only if empty', () => {
  const p = parse({ statusCode: 200, data: desc });
  const u = build(p, { responsibilities: ['Support'], requirements: ['Windows'], working_hours: '20 Std./Woche', location: 'Berlin',
    employment_type: null, start_date: null, application_deadline: null, application_instructions: 'Online', requested_documents: ['Lebenslauf'] });
  assert.deepStrictEqual(Object.keys(u).sort(), ['job_availability', 'job_check', 'job_checked_at', 'job_details', 'job_key', 'notes', 'weekly_hours']);
  assert.match(u.notes, /^Anruf Montag \| job_check=description_public availability=unknown /);
  assert.match(u.job_details, /Aufgaben:\n- Support/);
  const u2 = build({ ...p, existing_weekly_hours: '15' }, { responsibilities: [], requirements: [], working_hours: '20', location: null,
    employment_type: null, start_date: null, application_deadline: null, application_instructions: null, requested_documents: [] });
  assert.ok(!('weekly_hours' in u2));
  const x = build(parse({ statusCode: 401, data: 'Authenticating...' }));
  assert.ok(!('job_details' in x) && !('application_status' in x) && !('cover_letter' in x));
  assert.match(x.notes, /access_restricted.*manual review/);
  const same = build(parse({ statusCode: 401, data: 'Authenticating...' }, { ...src, previous_check: 'access_restricted' }));
  assert.strictEqual(same.notes, 'Anruf Montag');              // no duplicate note on unchanged status
});

test('select for check: canonical URLs, open statuses, retry/recheck timing', () => {
  const old = new Date(Date.now() - 30 * 3600e3).toISOString(), fresh = new Date().toISOString();
  const rows = [
    { job_key: 'a', job_url: src.job_url, application_status: 'needs_review' },
    { job_key: 'b', job_url: 'https://click.example/x', application_status: '' },
    { job_key: 'c', job_url: src.job_url, application_status: 'applied' },
    { job_key: 'd', job_url: src.job_url, job_check: 'expired', job_checked_at: old },
    { job_key: 'e', job_url: src.job_url, job_check: 'rate_limited', job_checked_at: old },
    { job_key: 'f', job_url: src.job_url, job_check: 'active', job_checked_at: fresh },
  ];
  const out = new Function('$input', 'URL', SELECT)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json.job_key);
  assert.deepStrictEqual(out, ['a', 'e']);
});

test('reassessment: only system-prepared, info-only needs_review with later verified details', () => {
  const sel = (rows) => new Function('$input', 'URL', APP_SELECT)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json);
  const base = { title: 'T', company: 'C', relevance_score: 50, recommendation: 'review', email_date: new Date().toISOString(),
    application_status: 'needs_review', cover_letter: 'old', cv_version: 'B', job_check: 'active',
    job_details: 'Aufgaben:\n- x'.repeat(10), job_checked_at: '2026-12-03T10:00:00.000Z' };
  const FP = 'letter_fp=' + fp('old');
  const ok = { ...base, job_key: 'ok', notes: `prepared 2026-12-02T22:41 | ${FP} | review: no_verified_job_url, insufficient_description` };
  const edited = { ...base, job_key: 'edited', cover_letter: 'old, then edited by hand', notes: ok.notes };
  const approved = { ...base, job_key: 'appr', application_status: 'approved', notes: ok.notes };
  const manual = { ...base, job_key: 'manual', notes: 'mein eigener Entwurf' };
  const other = { ...base, job_key: 'other', notes: 'prepared 2026-12-02T22:41 | review: generic_wording' };
  const before = { ...base, job_key: 'before', notes: 'prepared 2026-12-04T08:00 | review: insufficient_description' };
  const expired = { ...base, job_key: 'exp', job_check: 'expired', notes: ok.notes };
  const out = sel([ok, manual, other, before, expired, edited, approved]).filter((j) => j.ready);
  assert.deepStrictEqual(out.map((j) => j.job_key), ['ok']);
  assert.strictEqual(out[0].reassessment, true);
  assert.match(out[0].prompt_input, /Verifizierte Stellenanzeige/);
  assert.ok(!out[0].review_flags.includes('insufficient_description'));
});

test('backfill: URL written only when page title/company match; otherwise nothing about the page', () => {
  const bsrc = { ...src, url_backfill: true, title: 'Werkstudent IT (m/w/d)', company: 'Musterkunde GmbH', previous_check: '' };
  const page = (t) => `<title>${t}</title>` + desc + '<icon data-svg-class-name="apply-button__offsite-apply-icon-svg"></icon>';
  const ok = parse({ statusCode: 200, data: page('Werkstudent IT (w/m/d) at Musterkunde GmbH — Berlin') }, bsrc);
  assert.strictEqual(ok.url_verified, true);
  assert.strictEqual(ok.availability, 'open_indicated');
  assert.strictEqual(build(ok).job_url, bsrc.job_url);
  const bad = build(parse({ statusCode: 200, data: page('Senior Developer at Other AG') }, bsrc));
  assert.ok(!('job_url' in bad) && !('job_check' in bad) && !('job_details' in bad));
  assert.match(bad.notes, /url_backfill_rejected/);
  assert.strictEqual(parse({ statusCode: 200, data: desc + 'No longer accepting applications' }).availability, 'closed_confirmed');
  assert.strictEqual(parse({ statusCode: 404, data: '' }).availability, 'unknown');
});

test('duplicates: department suffix "(HR)" ignored; a closed vacancy blocks its twin; unrelated jobs untouched', () => {
  const sel = (rows) => new Function('$input', 'URL', APP_SELECT)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json);
  const d = new Date().toISOString();
  const closed = { job_key: 'hr', title: 'Werkstudent Betriebsorganisation (w/m/d)', company: 'Beispiel Energie Hub GmbH (HR)',
    location: 'Berlin', job_availability: 'closed_confirmed', email_date: d };
  const twin = { job_key: 'twin', title: 'Werkstudent Betriebsorganisation (w/m/d)', company: 'Beispiel Energie Hub GmbH',
    location: 'Berlin,Hannover', email_date: d };
  const otherTitle = { job_key: 'ot', title: 'Werkstudent Controlling (w/m/d)', company: 'Beispiel Energie Hub GmbH', location: 'Berlin', email_date: d };
  const otherCity = { job_key: 'oc', title: 'Werkstudent Betriebsorganisation (w/m/d)', company: 'Beispiel Energie Hub GmbH', location: 'Essen', email_date: d };
  const out = sel([closed, twin, otherTitle, otherCity]);
  const dups = Object.fromEntries(out.filter((j) => !j.ready).map((j) => [j.job_key, j.duplicate_reason]));
  assert.deepStrictEqual(dups, { twin: 'closed_vacancy' });
  assert.deepStrictEqual(out.filter((j) => j.ready).map((j) => j.job_key).sort(), ['oc', 'ot']);
});

test('duplicates: manually registered applications (no city/URL) block preparation of the same job', () => {
  const sel = (rows) => new Function('$input', 'URL', APP_SELECT)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json);
  const d = new Date().toISOString();
  const reg = { job_key: 'reg', title: 'Werkstudent ERP Beratung (m/w/d) in Berlin', company: 'Musterberatung', location: '', application_status: 'submitted' };
  const reg2 = { job_key: 'reg2', title: 'Werkstudent (w/m/d) Softwaretest & Anwenderdokumentation', company: 'Muster AG / Partnerfirma', location: '', application_status: 'submitted' };
  const alert1 = { job_key: 'a1', title: 'Werkstudent ERP Beratung (w/m/d) in Berlin', company: 'Musterberatung GmbH', location: 'Berlin', email_date: d };
  const alert2 = { job_key: 'a2', title: 'Werkstudent (m/w/d) Softwaretest & Anwenderdokumentation', company: 'Muster AG', location: 'Berlin', email_date: d };
  const other = { job_key: 'a3', title: 'Werkstudent ERP Basis', company: 'Musterberatung', location: 'Berlin', email_date: d };
  const out = sel([reg, reg2, alert1, alert2, other]);
  const dups = Object.fromEntries(out.filter((j) => !j.ready).map((j) => [j.job_key, j.duplicate_of]));
  assert.deepStrictEqual(dups, { a1: 'reg', a2: 'reg2' });
  assert.deepStrictEqual(out.filter((j) => j.ready).map((j) => j.job_key), ['a3']);
});

test('duplicates: same job ID / URL / title+company+city as an existing application is not prepared again', () => {
  const sel = (rows) => new Function('$input', 'URL', APP_SELECT)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json);
  const d = new Date().toISOString();
  const applied = { job_key: 'li', title: 'Werkstudent IT (m/w/d)', company: 'ACME GmbH', location: 'Berlin, Germany',
    job_url: 'https://www.linkedin.com/jobs/view/4123456789/', application_status: 'awaiting_approval', email_date: d };
  const xing = { job_key: 'xing', title: 'Werkstudent*in IT (w/m/d)', company: 'ACME', location: 'Berlin', email_date: d };
  const sameId = { job_key: 'li2', title: 'Other title', company: 'Z', location: 'Berlin', job_url: applied.job_url, email_date: d };
  const otherCity = { job_key: 'muc', title: 'Werkstudent IT', company: 'ACME GmbH', location: 'München', email_date: d };
  const noCity = { job_key: 'nocity', title: 'Werkstudent IT', company: 'ACME GmbH', location: '', email_date: d };
  const out = sel([applied, xing, sameId, otherCity, noCity]);
  const dups = Object.fromEntries(out.filter((j) => !j.ready).map((j) => [j.job_key, j.duplicate_reason]));
  assert.deepStrictEqual(dups, { xing: 'tcl', li2: 'url' });
  assert.deepStrictEqual(out.filter((j) => j.ready).map((j) => j.job_key).sort(), ['muc', 'nocity']);
});
