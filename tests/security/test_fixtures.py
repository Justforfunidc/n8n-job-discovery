"""Tests for tools/make_fixtures.py (synthetic input) and for the committed fixtures."""
import base64
import json
import os
import sys
import tempfile
import unittest
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import make_fixtures as M  # noqa: E402
import fixture_scan as F  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
OTP = "OtpSecret9f8e7d6c5b4a39281706"
MID = "MidTok3nAbCdEfGhIjKlMnOp12345"
CLICK = "Zq7Xw2Vb9Nm4Lk8Jh3Gf6Ds1Ap5Oi0Uy"
JWT = ("eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9."
       + base64.urlsafe_b64encode(b'{"purp":"MagicLink","cid":"synthetic"}').decode().rstrip("=")
       + ".c2lnbmF0dXJlU3ludGhldGljVGVzdFZhbHVlMTIz")
UUID = "3f2a9c1e-7b4d-4e8f-9a0b-1c2d3e4f5a6b"
SECRETS = [OTP, MID, CLICK, JWT, UUID, "18f0000000000abc", "jane.quartermaine", "Quartermaine"]


def synthetic_execution():
    li = f"https://www.linkedin.com/comm/jobs/view/4123456789/?trackingId=abc%3D%3D&otpToken={OTP}&midToken={MID}"
    ss_magic = (f"https://www.stepstone.de/v2/magiclink/exchange?magicLink={JWT}"
                "&returnUrl=%2Fjob%2F14000000%2Fapplication%2Fredirection%3Fcid%3DR_EM_" + MID)
    emails = [
        {"id": "18f0000000000abc", "threadId": "18f0000000000abc", "messageId": "<x@y>",
         "from": {"value": [{"address": "jobalerts-noreply@linkedin.com"}]},
         "to": {"value": [{"address": "jane.quartermaine@example.org", "name": "Jane Quartermaine"}]},
         "subject": "Jane, 1 new job", "date": "2026-12-02T08:00:00Z",
         "text": f"Your job alert\nWerkstudent IT (m/w/d)\nACME GmbH\nBerlin\nView job: {li}\n\n---------\n",
         "html": f'<a href="{li.replace("&", "&amp;")}">Werkstudent IT</a>'
                 f'<a href="https://de.linkedin.com/comm/in/jane-quartermaine-123?x={MID}">me</a>'
                 f'<meta name="x-id" content="2026-12-02-{UUID}">'},
        {"id": "18f0000000000abd", "from": {"value": [{"address": "info@jobagent.stepstone.de"}]},
         "to": {"value": [{"address": "jane.quartermaine@example.org", "name": "Jane Quartermaine"}]},
         "subject": "Jane Quartermaine, our recommendation: Tester", "date": "2026-12-02",
         "text": f"Hi Jane, it's a match!\nTester (m/w/d)\n{ss_magic}\n",
         "html": f'<a href="https://click.stepstone.de/f/a/{CLICK}~~/AAAmIhA~/{CLICK}~">Tester (m/w/d)</a>'
                 f'<a href="{ss_magic.replace("&", "&amp;")}">Apply</a>'
                 f'<a href="https://r.example/?u={quote("https://x.example/?token=" + OTP, safe="")}">n</a>'},
        {"id": "18f0000000000abe", "from": {"value": [{"address": "mailrobot@mail.xing.com"}]},
         "to": {"value": [{"address": "jane.quartermaine@example.org"}]},
         "subject": "Do you know Max Third-Party?", "text": "private", "html": ""},
    ]
    return {"id": "1", "data": {"resultData": {"runData": {"Get many messages": [
        {"data": {"main": [[{"json": e} for e in emails]]}}]}}}}


class TestMakeFixtures(unittest.TestCase):
    def build(self):
        d = tempfile.mkdtemp()
        raw = os.path.join(d, "exec.json")
        with open(raw, "w", encoding="utf-8") as f:
            json.dump(synthetic_execution(), f)
        out = os.path.join(d, "fx")
        manifest, skipped = M.build(out, [raw])
        blobs = {}
        for m in manifest:
            p = os.path.join(out, m["platform"], m["fixture_id"] + ".json")
            blobs[m["fixture_id"]] = open(p, encoding="utf-8").read()
        return manifest, skipped, blobs, out

    def test_no_sensitive_value_survives(self):
        manifest, skipped, blobs, _ = self.build()
        self.assertEqual(skipped, 1)                  # non-allow-listed sender dropped
        allblob = "\n".join(blobs.values())
        for s in SECRETS:
            for form in {s, quote(s, safe=""), quote(quote(s, safe=""), safe="")}:
                self.assertNotIn(form.lower(), allblob.lower(), msg=f"leak of synthetic secret len={len(s)}")
        self.assertNotIn("Third-Party", allblob)

    def test_public_ids_and_structure_preserved(self):
        manifest, _, blobs, out = self.build()
        li = json.loads(blobs["linkedin_job_alert_01"])
        self.assertIn("/jobs/view/4123456789/", li["text"])
        self.assertIn("otpToken=SYNTHQ", li["text"])          # param name kept, value synthetic
        self.assertIn("Werkstudent IT (m/w/d)\nACME GmbH\nBerlin", li["text"])
        self.assertIn("&amp;", li["html"])                      # HTML encoding preserved
        self.assertEqual(li["public_job_ids"], {"linkedin": ["4123456789"]})
        ss = json.loads(blobs["stepstone_recommendation_01"])
        self.assertEqual(ss["public_job_ids"], {"stepstone": ["14000000"]})
        self.assertIn("click.stepstone.de/f/a/SYNTHP", ss["html"])
        self.assertIn(M.SYNTH_JWT, ss["text"])
        self.assertEqual(F.scan_dir(out), {f + ".json": {} for f in blobs})

    def test_leak_aborts_without_writing(self):
        orig = M.Rewriter.text
        M.Rewriter.text = lambda self, s: s                    # simulate a broken rewriter
        try:
            d = tempfile.mkdtemp()
            raw = os.path.join(d, "exec.json")
            with open(raw, "w", encoding="utf-8") as f:
                json.dump(synthetic_execution(), f)
            with self.assertRaises(M.LeakError):
                M.build(os.path.join(d, "fx"), [raw])
            self.assertFalse(os.path.exists(os.path.join(d, "fx")))
        finally:
            M.Rewriter.text = orig


class TestCommittedFixtures(unittest.TestCase):
    def test_fixtures_exist_per_platform(self):
        manifest = json.load(open(os.path.join(FIXTURES, "manifest.json"), encoding="utf-8"))
        platforms = {m["platform"] for m in manifest}
        self.assertEqual(platforms, {"linkedin", "indeed", "xing", "stepstone"})

    def test_committed_fixtures_are_clean(self):
        res = F.scan_dir(FIXTURES)
        self.assertTrue(res)
        dirty = {f: i for f, i in res.items() if i}
        self.assertEqual(dirty, {}, msg="fixture scan found residual sensitive data (categories only)")

    def test_fixture_schema(self):
        keys = {"fixture_id", "platform", "template", "sender", "subject", "date", "source",
                "email_id", "text", "html", "public_job_ids", "observed_llm_jobs"}
        for root, _, files in os.walk(FIXTURES):
            for f in files:
                if f.endswith(".json") and f != "manifest.json":
                    fx = json.load(open(os.path.join(root, f), encoding="utf-8"))
                    self.assertEqual(set(fx), keys, f)
                    self.assertTrue(fx["email_id"].startswith("fixture-"))


if __name__ == "__main__":
    unittest.main()
