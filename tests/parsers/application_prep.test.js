// Tests for the Job Application Preparation Code nodes (synthetic data only).
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const NODES = path.join(__dirname, '..', '..', 'src', 'nodes');
const SELECT = fs.readFileSync(path.join(NODES, 'app_select_jobs.js'), 'utf8').replace('const LIMIT = 40;', 'const LIMIT = 3;');
const ASSEMBLE = fs.readFileSync(path.join(NODES, 'app_assemble_package.js'), 'utf8')
  .replace(/const CONTACT = \{.*?\};/, 'const CONTACT = {"name":"Test Person","city":"Berlin","email":"t@example.invalid","phone":"+49 000 0000000","linkedin":"linkedin.com/in/test"};');

const recent = new Date().toISOString();
const row = (o) => ({ json: { job_key: o.k, title: `Werkstudent IT ${o.k}`, company: 'ACME', location: 'Berlin', relevance_score: 50,
  recommendation: 'review', application_status: '', job_url: '', description: '', email_date: recent, ...o } });

function select(rows) {
  return new Function('$input', 'URL', SELECT)({ all: () => rows }, undefined).map((i) => i.json);
}

test('select: skips existing statuses, rejects and duplicates; orders by score; limits to 3', () => {
  const out = select([
    row({ k: 'a', relevance_score: 40 }), row({ k: 'b', relevance_score: 90, application_status: 'applied' }),
    row({ k: 'c', relevance_score: 80 }), row({ k: 'c', relevance_score: 80 }), row({ k: 'd', recommendation: 'reject', relevance_score: 99 }),
    row({ k: 'e', relevance_score: 60 }), row({ k: 'f', relevance_score: 45 }), row({ k: '' }),
  ]);
  assert.deepStrictEqual(out.map((j) => j.job_key), ['c', 'e', 'f']);
});

test('select: review flags and DeepSeek input contain no links or ids', () => {
  const [ok] = select([row({ k: 'x', job_url: 'https://www.linkedin.com/jobs/view/4123456789/', description: 'x'.repeat(100),
    gmail_url: 'https://mail.google.com/mail/u/0/#all/abc' })]);
  assert.deepStrictEqual(ok.review_flags, []);
  assert.doesNotMatch(ok.prompt_input, /https?:|mail\.google|job_key|#all/);
  const [bad] = select([row({ k: 'y', company: '', email_date: '2020-01-01' })]);
  assert.strictEqual(bad.has_identity, false);
  assert.deepStrictEqual(bad.review_flags, ['missing_identity', 'no_verified_job_url', 'insufficient_description', 'availability_uncertain']);
});

test('documents: attach CV + relevant Zeugnis only; ad requirements respected; missing docs flagged', () => {
  const docs = '[{"id":"AZ_X","label":"Zeugnis X","relevance":{"A":"high","B":"high","C":"medium"}},' +
               '{"id":"AZ_Y","label":"Zeugnis Y","relevance":{"A":"medium","B":"medium","C":"high"}}]';
  const code = ASSEMBLE.replace('const DOCS = [];', `const DOCS = ${docs};`);
  const run = (job, cv) => new Function('$', '$json', 'URL', code)(() => ({ item: { json: { job_key: 'k', title: 'T', company: 'C', review_flags: [], ...job } } }),
    { output: { cv_version: cv, language: 'de', subject: 's', letter: 'x'.repeat(400), used_facts: [], insufficient_information: false, review_notes: null } }, undefined).json;
  assert.deepStrictEqual(run({ doc_requirements: {} }, 'A').attachments, ['CV_A', 'AZ_X']);
  assert.deepStrictEqual(run({ doc_requirements: { zeugnisse: true } }, 'A').attachments, ['CV_A', 'AZ_X', 'AZ_Y']);
  const c = run({ doc_requirements: { enrollment: true } }, 'C');
  assert.deepStrictEqual(c.attachments, ['CV_C', 'AZ_Y']);
  assert.strictEqual(c.application_status, 'needs_review');
  assert.match(c.notes, /attachments=CV_C,AZ_Y.*missing_docs=Immatrikulationsbescheinigung/);
  assert.match(c.cover_letter, /Anlagen: Lebenslauf, Zeugnis Y$/);
  const [sel] = select([row({ k: 'z', description: 'Bitte senden Sie vollständige Unterlagen inkl. Immatrikulationsbescheinigung' })]);
  assert.strictEqual(sel.doc_requirements.zeugnisse, true);
  assert.strictEqual(sel.doc_requirements.enrollment, true);
});

test('documents: only explicit requests count; skill hints are not attachment requests', () => {
  const [a] = select([row({ k: 'a', description: 'Ein Microsoft-Zertifikat ist von Vorteil. Notenspiegel egal? Gute Noten sind ein Plus.' })]);
  assert.deepStrictEqual([a.doc_requirements.certificates, a.doc_requirements.transcript, a.doc_requirements.enrollment], [false, false, false]);
  const [b] = select([row({ k: 'b', description: 'Bitte senden Sie uns Lebenslauf und Notenspiegel.' })]);
  assert.strictEqual(b.doc_requirements.transcript, true);
});

test('wording: generic phrases and inflated skills are flagged for review', () => {
  const base = 'Sehr geehrte Damen und Herren,\n\n' + 'Ich habe Windows-Arbeitsplätze eingerichtet. '.repeat(10);
  const r = assemble({ job_key: 'k', title: 'T', company: 'C', review_flags: [] },
    { cv_version: 'A', language: 'de', subject: 's', letter: base + 'Die Stelle reizt mich besonders, SQL nutze ich routiniert.',
      used_facts: [], insufficient_information: false, review_notes: null });
  assert.match(r.notes, /generic_wording.*inflated_skill_claim/);
  assert.strictEqual(r.application_status, 'needs_review');
});

test('preservation: rows with existing package are skipped; manual notes are kept', () => {
  const out = select([row({ k: 'p', cover_letter: 'manual letter' }), row({ k: 'q', cv_version: 'B' }),
    row({ k: 'r', notes: 'Anruf am Montag' })]);
  assert.deepStrictEqual(out.map((j) => j.job_key), ['r']);
  const a = assemble({ ...out[0], review_flags: [] },
    { cv_version: 'A', language: 'de', subject: 's', letter: 'x'.repeat(400), used_facts: [], insufficient_information: false, review_notes: null });
  assert.match(a.notes, /^Anruf am Montag \| prepared /);
});

function assemble(job, output) {
  const $ = () => ({ item: { json: job } });
  return new Function('$', '$json', 'URL', ASSEMBLE)($, { output }, undefined).json;
}

test('assemble: contact inserted locally, model contact/URLs stripped, status by flags', () => {
  const letter = 'Sehr geehrte Damen und Herren,\n\n' + 'Ich bewerbe mich (01/2025 - 03/2025). '.repeat(12) +
    'Mehr unter https://evil.example und mail@evil.example oder +49 123 4567890.\n\nMit freundlichen Grüßen';
  const out = assemble({ job_key: 'k', title: 'T', company: 'C', review_flags: [] },
    { cv_version: 'A', language: 'de', subject: 'Bewerbung', letter, used_facts: [], insufficient_information: false, review_notes: null });
  assert.strictEqual(out.application_status, 'awaiting_approval');
  assert.ok(out.cover_letter.includes('Test Person') && out.cover_letter.includes('t@example.invalid'));
  assert.ok(out.cover_letter.includes('01/2025 - 03/2025'));
  assert.ok(!/evil\.example|\+49 123/.test(out.cover_letter));
  const r = assemble({ job_key: 'k', title: 'T', company: 'C', review_flags: ['no_verified_job_url'] },
    { cv_version: 'Z', language: 'xx', subject: '', letter: 'kurz', used_facts: [], insufficient_information: true, review_notes: 'x' });
  assert.strictEqual(r.application_status, 'needs_review');
  assert.strictEqual(r.cv_version, '');
  assert.match(r.notes, /no_verified_job_url.*cv_version_invalid.*llm_insufficient_information.*letter_too_short/);
});
