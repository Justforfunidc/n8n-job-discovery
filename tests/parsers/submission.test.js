// Tests for Job Application Submission Code nodes (synthetic data only).
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const N = path.join(__dirname, '..', '..', 'src', 'nodes');
const OWN = 'me@example.invalid';
const SELECT = fs.readFileSync(path.join(N, 'sub_select.js'), 'utf8').replace("const OWN_ADDRESS = '';", `const OWN_ADDRESS = '${OWN}';`);
const EMAIL = fs.readFileSync(path.join(N, 'sub_build_email.js'), 'utf8')
  .replace('const DOCS = {};', 'const DOCS = {"CV_A":{"fileName":"Lebenslauf.pdf","b64":"JVBERg=="},"AZ_MUSTER":{"fileName":"AZ.pdf","b64":"JVBERg=="}};');
const RESULTS = fs.readFileSync(path.join(N, 'sub_results.js'), 'utf8');
const letter = 'Betreff: Bewerbung als Werkstudent IT\n\nSehr geehrte Damen und Herren,\n\n' + 'Text. '.repeat(60) +
  '\n\nMit freundlichen Grüßen\nMax\n\nAnlagen: Lebenslauf IT-Support';
const notes = 'prepared 2026-12-02T22:41 | attachments=CV_A,AZ_MUSTER | letter_fp=x';
const select = (rows, src = SELECT) => new Function('$input', 'URL', src)({ all: () => rows.map((json) => ({ json })) }, undefined).map((i) => i.json);
const row = (o) => ({ cover_letter: letter, notes, application_email: 'jobs@acme.de', application_email_source: 'public job page', ...o });

test('select: only user approvals act; no verified e-mail -> portal; stale sending never resent; closed not sent', () => {
  const out = select([
    row({ job_key: 'a', application_status: 'awaiting_approval' }),
    row({ job_key: 'b', application_status: 'approved' }),
    row({ job_key: 'c', application_status: 'approved', application_email: '' }),
    row({ job_key: 'e', application_status: 'sending' }),
    row({ job_key: 'f', application_status: 'submitted' }),
    row({ job_key: 'g', application_status: 'approved', job_availability: 'closed_confirmed' }),
    row({ job_key: 'h', application_status: 'send_approved' }),                         // no preview yet
  ]);
  const by = Object.fromEntries(out.map((o) => [o.job_key, o]));
  assert.deepStrictEqual(Object.keys(by).sort(), ['b', 'c', 'e', 'g', 'h']);
  assert.deepStrictEqual([by.b.action, by.b.recipient, by.b.attachments], ['preview', 'jobs@acme.de', 'CV_A,AZ_MUSTER']);
  assert.strictEqual(by.c.new_status, 'portal_required');
  assert.strictEqual(by.e.new_status, 'check_sent');
  assert.strictEqual(by.g.new_status, 'needs_review');
  assert.strictEqual(by.h.new_status, 'approved');
});

test('send only if recipient/letter/attachments are unchanged since the preview', () => {
  const [p] = select([row({ job_key: 'b', application_status: 'approved' })]);
  const previewed = `${notes} | preview sent email_fp=${p.email_fp}`;
  const [ok] = select([row({ job_key: 'b', application_status: 'send_approved', notes: previewed })]);
  assert.strictEqual(ok.action, 'send');
  const [changed] = select([row({ job_key: 'b', application_status: 'send_approved', notes: previewed, cover_letter: letter + ' edited' })]);
  assert.deepStrictEqual([changed.action, changed.new_status], ['flag', 'approved']);
  const [otherTo] = select([row({ job_key: 'b', application_status: 'send_approved', notes: previewed, application_email: 'x@other.de' })]);
  assert.strictEqual(otherTo.new_status, 'approved');
});

const build = (sel, src) => new Function('$', 'URL', src)(() => ({ item: { json: sel } }), undefined);

test('preview goes to the own address with recipient/subject/attachments listed; final goes to the employer', () => {
  const [p] = select([row({ job_key: 'b', application_status: 'approved' })]);
  const pv = build(p, EMAIL);
  assert.strictEqual(pv.json.to, OWN);
  assert.match(pv.json.subject, /^\[VORSCHAU/);
  assert.match(pv.json.body, /Empfänger \(Arbeitgeber\): jobs@acme\.de[\s\S]*Anlagen: Lebenslauf\.pdf, AZ\.pdf/);
  assert.strictEqual(pv.json.attachment_props, 'att_0,att_1');
  const fin = build({ ...p, action: 'send' }, EMAIL.replace('const PREVIEW = true;', 'const PREVIEW = false;'));
  assert.deepStrictEqual([fin.json.to, fin.json.subject], ['jobs@acme.de', 'Bewerbung als Werkstudent IT']);
  assert.ok(!/^Betreff/.test(fin.json.body) && !/VORSCHAU/.test(fin.json.body));
  assert.throws(() => build({ ...p, attachments: 'CV_A,AZ_XYZ' }, EMAIL), /attachments missing/);
});

test('test mode: every e-mail (preview and final) goes to the own address only', () => {
  const src = SELECT.replace('const TEST_MODE = false;', 'const TEST_MODE = true;');
  const [t] = select([row({ job_key: 'a', application_status: 'awaiting_approval', application_email: 'hr@employer.de' })], src);
  assert.strictEqual(t.recipient, OWN);
  const fin = build(t, EMAIL.replace('const PREVIEW = true;', 'const PREVIEW = false;').replace('const TEST_MODE = false;', 'const TEST_MODE = true;'));
  assert.strictEqual(fin.json.to, OWN);
  assert.throws(() => build({ ...t, recipient: 'hr@employer.de' },
    EMAIL.replace('const PREVIEW = true;', 'const PREVIEW = false;').replace('const TEST_MODE = false;', 'const TEST_MODE = true;')), /own address/);
});

function result(mode, json, sel) {
  const code = RESULTS.replace("const MODE = 'preview';", `const MODE = '${mode}';`);
  return new Function('$', '$json', 'URL', code)(() => ({ item: { json: sel } }), json, undefined).json;
}

test('results: submitted only after Gmail SENT confirmation; any unclear result -> check_sent (never resent)', () => {
  const sel = { job_key: 'd', existing_notes: 'Anruf', recipient: 'jobs@acme.de', recipient_source: 'x', attachments: 'CV_A', email_fp: 'abc-1' };
  assert.strictEqual(result('sending', {}, sel).application_status, 'sending');
  const ok = result('sent', { id: 'm1', labelIds: ['SENT'] }, sel);
  assert.strictEqual(ok.application_status, 'submitted');
  assert.match(ok.application_date, /^\d{4}-\d{2}-\d{2}$/);
  assert.match(ok.notes, /^Anruf \| submitted .*gmail_message_id=m1/);
  assert.strictEqual(result('sent', { error: { message: 'socket hang up' } }, sel).application_status, 'check_sent');
  assert.strictEqual(result('sent', { id: 'm', labelIds: ['DRAFT'] }, sel).application_status, 'check_sent');
  const pv = result('preview', { id: 'p1', labelIds: ['SENT'] }, sel);
  assert.strictEqual(pv.application_status, 'preview_sent');
  assert.match(pv.notes, /email_fp=abc-1/);
  assert.throws(() => result('preview', { error: 'x' }, sel), /not confirmed/);
  for (const r of [ok, pv]) assert.ok(!('cover_letter' in r) && !('cv_version' in r));
});

test('built workflow: each result node runs in its own mode; final send has no retry; no documents in project copy', () => {
  const wf = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'workflow', 'Job Application Submission.json'), 'utf8'));
  const n = Object.fromEntries(wf.nodes.map((x) => [x.name, x]));
  const mode = (name) => (n[name].parameters.jsCode.match(/const MODE = '(\w+)'/) || [])[1];
  assert.deepStrictEqual(['Preview Result', 'Prepare Sending', 'Send Result', 'Flag Result'].map(mode), ['preview', 'sending', 'sent', 'flag']);
  assert.strictEqual(n['Send Application'].onError, 'continueRegularOutput');
  assert.ok(!n['Send Application'].retryOnFail);
  assert.match(n['Build Final Email'].parameters.jsCode, /const PREVIEW = false;/);
  assert.match(n['Build Email'].parameters.jsCode, /const PREVIEW = true;/);
  assert.ok(!JSON.stringify(wf).includes('JVBER'));
  assert.strictEqual(wf.active, false);
});

test('enrichment: application e-mail only from public text near an application keyword, exactly one', () => {
  const PARSE = fs.readFileSync(path.join(N, 'details_parse.js'), 'utf8');
  const src = { platform: 'LinkedIn', title: 'T', company: 'C' };
  const run = (txt) => new Function('$', '$json', 'URL', PARSE)(() => ({ item: { json: src } }),
    { statusCode: 200, data: `<div class="show-more-less-html__markup">${'Aufgaben. '.repeat(30)}${txt}</div>` }, undefined).json;
  assert.strictEqual(run('Bewerbungen bitte an karriere@acme.de senden.').application_email, 'karriere@acme.de');
  assert.strictEqual(run('Datenschutz: datenschutz@acme.de').application_email, null);
  assert.strictEqual(run('Bewerbung an a@acme.de oder Bewerbung an b@acme.de').application_email, null);
  // Session 4.8.2: support / upload-help addresses are not application recipients
  assert.strictEqual(run('Bitte bewirb dich über unser Portal. Sollten Sie Schwierigkeiten mit dem Upload Ihrer Daten haben, wenden Sie sich per Email an bewerbung@musterfirma.example.').application_email, null);
  assert.strictEqual(run('Bei Fragen zur Bewerbung: recruiting@acme.de').application_email, null);
  assert.strictEqual(run('Bewerbungen bitte an support@acme.de').application_email, null);
  assert.strictEqual(run('Wir freuen uns auf deine Bewerbung. Bitte sende deine Bewerbung an jobs@acme.de.').application_email, 'jobs@acme.de');
});
