// URL association tests for the v2 Clean & Extract + Restore Source Metadata Code nodes.
// Run: node --test "tests/parsers/**/*.test.js"
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { loadFixtures } = require('./fixtures.test.js');

const NODES = path.join(__dirname, '..', '..', 'src', 'nodes');
const CLEAN_CODE = fs.readFileSync(path.join(NODES, 'clean_extract.js'), 'utf8');
const RESTORE_CODE = fs.readFileSync(path.join(NODES, 'restore_source_metadata.js'), 'utf8');
const PLATFORMS = ['linkedin', 'indeed', 'xing', 'stepstone'];
const CANONICAL = /^https:\/\/(www\.linkedin\.com\/jobs\/view\/\d+\/|de\.indeed\.com\/viewjob\?jk=[0-9a-f]{16})$/;

function runClean(fx) {
  const email = { id: fx.email_id.replace(/[^A-Za-z0-9]/g, ''), from: { value: [{ address: fx.sender }] },
    subject: fx.subject, date: fx.date, text: fx.text, html: fx.html };
  // URL/URLSearchParams are shadowed as undefined: the n8n task-runner sandbox does not provide them.
  const fn = new Function('$input', 'URL', 'URLSearchParams', CLEAN_CODE);
  const out = fn({ all: () => [{ json: email }] }, undefined, undefined);
  assert.strictEqual(out.length, 1);
  return out[0].json;
}

function runRestore(clean, jobs, job) {
  const $ = (name) => ({ item: { json: name === 'Clean & Extract Job Alerts' ? clean : { output: { jobs } } } });
  return new Function('$', '$json', 'URL', 'URLSearchParams', RESTORE_CODE)($, { job }, undefined, undefined).json;
}

const norm = (s) => String(s || '').replace(/&amp;/g, '&').normalize('NFKC').toLowerCase()
  .replace(/\.{2,}|…/g, ' ').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

// Position of the n-th line that is the title (decoded; truncated titles match by prefix).
function titlePos(text, title, nth) {
  const t = String(title || '').replace(/&amp;/g, '&').replace(/(\.{2,}|…)$/, '').trim();
  if (!t) return -1;
  let pos = 0, seen = 0;
  for (const line of text.split('\n')) {
    const l = line.replace(/&amp;/g, '&').replace(/(\.{2,}|…)$/, '').trim();
    if (l && (l === t || (Math.min(l.length, t.length) >= 20 && (l.startsWith(t) || t.startsWith(l))))) {
      if (seen++ === nth) return pos;
    }
    pos += line.length + 1;
  }
  return -1;
}

// Independent oracle on the ORIGINAL fixture text: first public job ID after the title line.
function oracleId(fx, title, nth) {
  const i = titlePos(fx.text, title, nth);
  if (i < 0) return undefined;
  const m = fx.text.slice(i).match(/jobs\/view\/(\d{6,})|[?&]jk=([0-9a-f]{16})|(pagead\/clk|xing\.com\/m\/|click\.stepstone)/);
  if (!m || m[3]) return null;   // next vacancy link has no public ID
  return m[1] || m[2];
}

// Oracle ref on the cleaned content: first marker after the title line.
function oracleRef(content, title, nth) {
  const i = titlePos(content, title, nth);
  if (i < 0) return null;
  const m = content.slice(i).match(/\[(JOB_REF_\d{3})\]/);
  return m ? m[1] : null;
}

function nthIndex(jobs) {
  const seen = {};
  return jobs.map((j) => { const k = j.title; seen[k] = (seen[k] || 0) + 1; return seen[k] - 1; });
}

function associate(fx, mode) {
  const clean = runClean(fx);
  const nth = nthIndex(fx.observed_llm_jobs);
  const base = fx.observed_llm_jobs.map((j, i) => ({ ...j, job_ref: oracleRef(clean.content, j.title, nth[i]) }));
  let jobs = base;
  if (mode === 'no_ref') jobs = base.map((j) => ({ ...j, job_ref: null }));
  if (mode === 'shifted') {
    jobs = base.map((j, i) => ({ ...j, job_ref: base[(i + 1) % base.length].job_ref }));
  }
  return { clean, results: jobs.map((j, i) => ({ job: j, out: runRestore(clean, jobs, j), expectedId: oracleId(fx, j.title, nth[i]) })) };
}

test('clean: content and reference map never contain tracking links or tokens', () => {
  for (const p of PLATFORMS) {
    for (const fx of loadFixtures(p)) {
      const c = runClean(fx);
      assert.doesNotMatch(c.content, /https?:\/\/|www\.|SYNTH|eyJ|otpToken|magicLink/i, fx.fixture_id);
      for (const r of c.job_refs) {
        if (r.job_url) assert.match(r.job_url, CANONICAL, fx.fixture_id);
        // case-insensitive: contexts are lower-cased and punctuation-free (exec 74 regression)
        const ctx = `${r.context}\n${r.context_after || ''}`;
        assert.doesNotMatch(ctx, /synth|eyj|\bclick\b|\bcts\b|\bhttps?\b|\bwww\b/i, fx.fixture_id);
        assert.doesNotMatch(JSON.stringify(r), /SYNTH|eyJ|click\.|cts\.|\/m\//, fx.fixture_id);
      }
      assert.ok(!('job_links' in c));
    }
  }
});

test('clean: every public job ID of the fixture becomes exactly one verified reference', () => {
  for (const p of ['linkedin', 'indeed']) {
    for (const fx of loadFixtures(p)) {
      const c = runClean(fx);
      const ids = c.job_refs.filter((r) => r.url_status === 'verified_id').map((r) => r.platform_job_id).sort();
      assert.deepStrictEqual(ids, [...(fx.public_job_ids[p] || [])].sort(), fx.fixture_id);
      for (const r of c.job_refs) assert.ok(c.content.includes(`[${r.ref}]`));
    }
  }
});

test('restore: correct refs give the oracle URL; wrong/missing refs never produce a wrong URL', () => {
  for (const p of PLATFORMS) {
    for (const fx of loadFixtures(p)) {
      for (const mode of ['correct', 'no_ref', 'shifted']) {
        for (const { out, expectedId } of associate(fx, mode).results) {
          if (out.job_url && expectedId !== undefined) {
            assert.strictEqual(out.platform_job_id, expectedId, `${fx.fixture_id} ${mode} wrong URL`);
          }
          if (!out.job_url) assert.strictEqual(out.job_link, out.gmail_url);
          assert.ok(!out.job_url || CANONICAL.test(out.job_url));
        }
      }
    }
  }
});

test('restore: LLM-rewritten gender markers still match (seen live in exec 72)', () => {
  const fx = loadFixtures('linkedin')[0];
  const clean = runClean(fx);
  const j = fx.observed_llm_jobs.find((x) => /\(m\/w\/d\)/.test(x.title));
  const ref = oracleRef(clean.content, j.title, 0);
  const swapped = { ...j, title: j.title.replace('(m/w/d)', '(w/m/d)'), job_ref: ref };
  const out = runRestore(clean, [swapped], swapped);
  assert.strictEqual(out.ref_association, 'matched');
  assert.ok(out.job_url);
});

test('restore: invented and duplicate refs are flagged, not trusted', () => {
  const fx = loadFixtures('linkedin')[0];
  const clean = runClean(fx);
  const [a, b] = fx.observed_llm_jobs;
  let out = runRestore(clean, [{ ...a, job_ref: 'JOB_REF_999' }], { ...a, job_ref: 'JOB_REF_999' });
  assert.match(out.ref_association, /invalid_ref/);
  const refA = oracleRef(clean.content, a.title, 0);
  const dup = [{ ...a, job_ref: refA }, { ...b, job_ref: refA }];
  out = runRestore(clean, dup, dup[1]);
  assert.match(out.ref_association, /ambiguous_ref/);
  assert.notStrictEqual(out.job_ref, refA);               // b must not inherit a's URL
  out = runRestore(clean, [{ title: 'Unknown Role XYZ', job_ref: null }], { title: 'Unknown Role XYZ', job_ref: null });
  assert.strictEqual(out.job_url, null);
  assert.strictEqual(out.url_status, 'unassociated');
  assert.strictEqual(out.job_link, out.gmail_url);
});

test('summary: URL coverage and association accuracy per platform', () => {
  const rows = [];
  for (const p of PLATFORMS) {
    for (const mode of ['correct', 'no_ref', 'shifted']) {
      const s = { platform: p, mode, vacancies: 0, associated: 0, recovered: 0, unassociated: 0, verified_url: 0, url_correct: 0, url_wrong: 0, expected_url: 0 };
      for (const fx of loadFixtures(p)) {
        for (const { out, expectedId } of associate(fx, mode).results) {
          s.vacancies++;
          if (out.ref_association === 'matched') s.associated++;
          else if (out.ref_association.startsWith('recovered')) s.recovered++;
          else s.unassociated++;
          if (expectedId) s.expected_url++;
          if (out.job_url) {
            s.verified_url++;
            if (expectedId && out.platform_job_id === expectedId) s.url_correct++;
            else s.url_wrong++;
          }
        }
      }
      rows.push(s);
    }
  }
  console.log('\nplatform   mode     vac  matched recov unassoc | expected_url verified_url correct wrong');
  for (const r of rows) {
    console.log(`${r.platform.padEnd(10)} ${r.mode.padEnd(8)} ${String(r.vacancies).padStart(3)} ${String(r.associated).padStart(8)} ${String(r.recovered).padStart(5)} ${String(r.unassociated).padStart(7)} | ${String(r.expected_url).padStart(12)} ${String(r.verified_url).padStart(12)} ${String(r.url_correct).padStart(7)} ${String(r.url_wrong).padStart(5)}`);
  }
  for (const r of rows) assert.strictEqual(r.url_wrong, 0, `${r.platform}/${r.mode}`);
});

// --- Regression: consecutive vacancies with an IDENTICAL title ------------------------------------
// Before the fix, the company check also accepted the lines AFTER a marker, which belong to the next
// vacancy block. With two identical titles in a row and a wrong LLM ref, the second vacancy received
// the first vacancy's URL (found while preparing the public repository).

test('regression: identical consecutive titles + swapped refs never produce the neighbour\'s URL', () => {
  const fx = loadFixtures('linkedin').find((f) => f.fixture_id === 'linkedin_job_alert_02');
  const [a, b] = fx.observed_llm_jobs;
  assert.strictEqual(a.title, b.title, 'fixture must contain two identical consecutive titles');
  const clean = runClean(fx);
  const [r1, r2] = clean.job_refs.map((r) => r.ref);
  const idOf = (ref) => clean.job_refs.find((r) => r.ref === ref).platform_job_id;
  // correct refs: each vacancy keeps its own URL
  const ok = [{ ...a, job_ref: r1 }, { ...b, job_ref: r2 }];
  assert.strictEqual(runRestore(clean, ok, ok[0]).platform_job_id, idOf(r1));
  assert.strictEqual(runRestore(clean, ok, ok[1]).platform_job_id, idOf(r2));
  // swapped refs: the check must reject them; recovery by unique title+company restores the right URL
  const swapped = [{ ...a, job_ref: r2 }, { ...b, job_ref: r1 }];
  const outA = runRestore(clean, swapped, swapped[0]);
  const outB = runRestore(clean, swapped, swapped[1]);
  assert.notStrictEqual(outB.ref_association, 'matched', 'second vacancy must not accept the first ref');
  for (const [out, own] of [[outA, idOf(r1)], [outB, idOf(r2)]]) {
    assert.ok(out.platform_job_id === own || out.job_url === null, `wrong URL ${out.platform_job_id}`);
  }
  assert.strictEqual(outB.platform_job_id, idOf(r2));
  assert.match(outB.ref_association, /^recovered_by_title/);
});

test('regression: company after the marker counts only until the same title appears again', () => {
  // Hand-made reference map in the "title / link / company" layout (Stepstone/XING style).
  const T = 'werkstudent it support m w d';
  const clean = {
    platform: 'Test', email_id: 'e1', subject: 's', date: 'd', gmail_url: 'https://mail.google.com/mail/u/0/#all/e1',
    job_refs: [
      { ref: 'JOB_REF_001', platform_job_id: '9000000901', job_url: 'https://www.linkedin.com/jobs/view/9000000901/',
        context: `jobs for you\n${T}`, context_after: 'alpha gmbh\nberlin' },
      { ref: 'JOB_REF_002', platform_job_id: '9000000902', job_url: 'https://www.linkedin.com/jobs/view/9000000902/',
        context: `alpha gmbh\nberlin\n${T}`, context_after: 'beta ag\npotsdam' },
    ],
  };
  const a = { title: 'Werkstudent IT-Support (m/w/d)', company: 'Alpha GmbH' };
  const b = { title: 'Werkstudent IT-Support (m/w/d)', company: 'Beta AG' };
  // Alpha with Beta's ref: "alpha gmbh" is in ref 2's window, but BEFORE the title line -> other block.
  let jobs = [{ ...a, job_ref: 'JOB_REF_002' }, { ...b, job_ref: 'JOB_REF_001' }];
  const outA = runRestore(clean, jobs, jobs[0]);
  const outB = runRestore(clean, jobs, jobs[1]);
  assert.strictEqual(outA.platform_job_id, '9000000901');
  assert.strictEqual(outB.platform_job_id, '9000000902');
  // Next block repeats the title right after the marker: its company must not count for ref 1.
  const c2 = { ...clean, job_refs: [{ ...clean.job_refs[0], context_after: `${T}\nbeta ag\npotsdam` }] };
  jobs = [{ ...b, job_ref: 'JOB_REF_001' }];
  const outC = runRestore(c2, jobs, jobs[0]);
  assert.strictEqual(outC.job_url, null);
  assert.strictEqual(outC.url_status, 'unassociated');
});
