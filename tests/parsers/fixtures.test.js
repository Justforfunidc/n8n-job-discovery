// Fixture loader smoke test (invented sample fixtures, see tools/make_sample_fixtures.py). Run: node --test "tests/parsers/**/*.test.js"
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const FIXTURES = path.join(__dirname, '..', 'fixtures');

function loadFixtures(platform) {
  const dir = path.join(FIXTURES, platform);
  return fs.readdirSync(dir).filter((f) => f.endsWith('.json'))
    .map((f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')));
}

const EXPECTED = { linkedin: 2, indeed: 2, xing: 1, stepstone: 2 };

for (const [platform, count] of Object.entries(EXPECTED)) {
  test(`${platform}: fixtures load with the parser input shape`, () => {
    const fx = loadFixtures(platform);
    assert.strictEqual(fx.length, count);
    for (const f of fx) {
      assert.strictEqual(f.platform, platform);
      for (const k of ['email_id', 'sender', 'subject', 'text', 'html']) assert.strictEqual(typeof f[k], 'string', k);
      assert.ok(f.text.length > 0 || f.html.length > 0);
    }
  });
}

test('linkedin: public job IDs are present in the vacancy links', () => {
  for (const f of loadFixtures('linkedin')) {
    for (const id of f.public_job_ids.linkedin || []) assert.ok(f.text.includes(`/jobs/view/${id}/`));
  }
});

module.exports = { loadFixtures };
