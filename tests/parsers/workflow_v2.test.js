// Consistency tests for workflow/Job Alert v2.json. Run: node --test "tests/parsers/**/*.test.js"
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..', '..');
const wf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflow', 'Job Alert v2.json'), 'utf8'));
const node = (name) => wf.nodes.find((n) => n.name === name);

test('v2 is a new, inactive workflow and embeds exactly the tested node code', () => {
  assert.strictEqual(wf.id, undefined);
  assert.strictEqual(wf.active, false);
  assert.strictEqual(node('Clean & Extract Job Alerts').parameters.jsCode,
    fs.readFileSync(path.join(ROOT, 'src', 'nodes', 'clean_extract.js'), 'utf8'));
  assert.strictEqual(node('Restore Source Metadata').parameters.jsCode,
    fs.readFileSync(path.join(ROOT, 'src', 'nodes', 'restore_source_metadata.js'), 'utf8'));
  for (const n of ['Basic LLM Chain', 'Structured Output Parser', 'Split Out', 'Filter', 'Remove Duplicates', 'Sort by relevance']) {
    assert.ok(node(n), n);
  }
});

test('LLM prompt and schema request job_ref; prompt never receives the reference map', () => {
  const llm = node('Basic LLM Chain').parameters;
  assert.strictEqual(llm.text, '={{ $json.content }}');
  assert.match(llm.messages.messageValues[0].message, /JOB_REF_001/);
  const items = JSON.parse(node('Structured Output Parser').parameters.inputSchema).properties.jobs.items;
  assert.deepStrictEqual(items.properties.job_ref.type, ['string', 'null']);
  assert.ok(items.required.includes('job_ref'));
});

test('existing vacancies are recognised (URL, normalized title/company/city, truncated titles); uncertain ones flagged', () => {
  const code = node('Preserve Known URLs').parameters.jsCode;
  const url = 'https://www.linkedin.com/jobs/view/4123456789/';
  const rows = [
    { json: { job_key: 'a', title: 'Werkstudent*in IT', company: 'ACME GmbH', location: 'Berlin', job_url: url,
              application_status: 'submitted', notes: 'manuell', cover_letter: 'L' } },
    { json: { job_key: 'b', title: 'Werkstudent Objektverwaltung (w/m/d)', company: 'Beispiel Immobilien GmbH', location: 'Berlin', job_url: '' } },
    { json: { job_key: 'c', title: 'Werkstudent ERP Beratung (m/w/d)', company: 'Musterberatung', location: '', application_status: 'submitted' } },
    { json: {} },                                             // empty sheet / alwaysOutputData item
  ];
  const jobs = [
    { title: 'Werkstudent*in IT (w/m/d)', company: 'ACME', location: 'Berlin, Berlin, Germany', job_url: url },      // same URL
    { title: 'Werkstudent Objektverwaltung (w/m/d), S...', company: 'Beispiel Immobilien GmbH', location: 'Berlin',
      job_url: 'https://www.linkedin.com/jobs/view/4999999999/' },                                                // truncated -> known, URL filled
    { title: 'Praktikant / Werkstudent ERP Beratung (m/w/d)', company: 'Musterberatung GmbH', location: 'Berlin', reason: 'R' }, // possible dup
    { title: 'Werkstudent Controlling', company: 'ACME GmbH', location: 'Berlin', job_url: null },                // new (other title)
    { title: 'Werkstudent Controlling', company: 'ACME GmbH', location: 'Berlin', job_url: null },                // same run duplicate
  ];
  const $ = () => ({ all: () => jobs.map((json) => ({ json })) });
  const out = new Function('$input', '$', code)({ all: () => rows }, $).map((i) => i.json);
  assert.strictEqual(out.length, 3);
  assert.deepStrictEqual([out[0].job_key, out[0].is_new, out[0].job_url], ['b', false, 'https://www.linkedin.com/jobs/view/4999999999/']);
  assert.ok(out[1].is_new && /Mögliches Duplikat von: Werkstudent ERP Beratung/.test(out[1].reason));
  assert.ok(out[2].is_new && !out[2].possible_duplicate_of && out[2].title === 'Werkstudent Controlling');
  const conn = wf.connections;
  assert.strictEqual(conn['Sort by relevance'].main[0][0].node, 'Read Existing Jobs');
  assert.strictEqual(conn['Preserve Known URLs'].main[0][0].node, 'Append or update row in sheet');
  const rd = node('Read Existing Jobs');
  assert.ok(rd.executeOnce && rd.alwaysOutputData);
  assert.strictEqual(rd.parameters.operation, 'read');
});

test('test variant: 10 non-LinkedIn mails, Sheets write and Gmail send disabled', () => {
  const t = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflow', 'Job Alert v2 (test).json'), 'utf8'));
  const tn = (n) => t.nodes.find((x) => x.name === n);
  assert.strictEqual(tn('Get many messages').parameters.limit, 10);
  assert.strictEqual(tn('Append or update row in sheet').disabled, true);
  assert.strictEqual(tn('Send a message').disabled, true);
  assert.strictEqual(t.active, false);
  assert.strictEqual(t.id, undefined);
});

test('report shows a job button only for allow-listed canonical URLs', () => {
  const code = node('Generate Daily Job Report').parameters.jsCode;
  const base = { title: 'T', company: 'C', relevance_score: 80, gmail_url: 'https://mail.google.com/mail/u/0/#all/abc123' };
  const jobs = [
    { ...base, job_url: 'https://www.linkedin.com/jobs/view/4123456789/' },
    { ...base, job_url: 'https://click.example.com/?otpToken=SYNTH' },
    { ...base, job_url: null },
  ];
  const items = [...jobs.map((j) => ({ ...j, is_new: true })), { ...base, title: 'Known', is_new: false },
    { ...base, title: 'Maybe', is_new: true, possible_duplicate_of: 'X – Y (Status: submitted)' }];
  const $ = () => ({ all: () => items.map((json) => ({ json })) });
  const out = new Function('$input', '$', code)({ all: () => [] }, $);
  const html = out[0].json.html;
  assert.strictEqual(out[0].json.total_jobs, 3);                       // only genuinely new jobs counted
  assert.strictEqual((html.match(/Stellenanzeige öffnen/g) || []).length, 1);
  assert.ok(html.includes('https://www.linkedin.com/jobs/view/4123456789/'));
  assert.ok(!html.includes('click.example.com') && !html.includes('Known'));
  assert.ok(html.includes('Mögliche Duplikate') && html.includes('Maybe'));
});
