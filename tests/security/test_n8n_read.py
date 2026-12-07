"""Security tests for tools/n8n_read.py without network access (API calls are stubbed)."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("N8N_URL", "http://localhost:5678")
import n8n_read as R  # noqa: E402

OTP = "OtpSecret9f8e7d6c5b4a39281706"
FAKE_EXEC = {
    "id": "999", "status": "success", "mode": "manual", "startedAt": "2026-01-01T00:00:00Z",
    "data": {"resultData": {"lastNodeExecuted": "X", "runData": {
        "Get many messages": [{"executionStatus": "success", "data": {"main": [[{"json": {
            "id": "18f0000000000001", "subject": "Hi Jane, 6 new jobs",
            "to": {"value": [{"address": "jane.quartermaine@example.org", "name": "Jane Quartermaine"}]},
            "html": f"<a href='https://www.linkedin.com/comm/jobs/view/1/?otpToken={OTP}'>",
            "text": f"View job: https://www.linkedin.com/comm/jobs/view/4123456789/?otpToken={OTP}",
            "job_links": [f"https://www.linkedin.com/comm/jobs/view/4123456789/?otpToken={OTP}"],
        }}]]}}],
    }}},
}


class TestN8nRead(unittest.TestCase):
    def setUp(self):
        self._get = R.get
        R.get = lambda path, **p: FAKE_EXEC
        R.TERMS = []

    def tearDown(self):
        R.get = self._get

    def run_cmd(self, fn, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with redirect_stdout(out), redirect_stderr(err):
            try:
                fn(*args)
            except SystemExit as e:
                code = e.code
        return out.getvalue(), err.getvalue(), code

    def test_raw_mail_fields_refused(self):
        for f in ("html", "text", "textAsHtml", "headers", "payload.body", "x.html"):
            out, err, code = self.run_cmd(R.cmd_fields, "999", "Get many messages", f)
            self.assertNotEqual(code, 0)
            self.assertNotIn(OTP, out + str(code))

    def test_fields_output_sanitized(self):
        out, err, code = self.run_cmd(R.cmd_fields, "999", "Get many messages", "subject,job_links,to")
        self.assertEqual(code, 0, err)
        self.assertNotIn(OTP, out)
        self.assertNotIn("Jane", out)
        self.assertNotIn("example.org", out)
        self.assertIn("<URL www.linkedin.com/comm/jobs/view/<ID>/?otpToken>", out)

    def test_save_refuses_project_dir(self):
        out, err, code = self.run_cmd(R.cmd_save, "999", os.path.join(ROOT, "tests", "raw.json"))
        self.assertIn("Refusing", str(code))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "tests", "raw.json")))

    def test_save_outside_project_prints_no_data(self):
        with tempfile.TemporaryDirectory() as d:
            if os.path.normcase(d).startswith(os.path.normcase(ROOT)):
                self.skipTest("temp dir inside project")
            out, err, code = self.run_cmd(R.cmd_save, "999", os.path.join(d, "raw.json"))
            if code and "OneDrive" in str(code):
                self.skipTest("temp dir inside OneDrive")
            self.assertEqual(code, 0)
            self.assertNotIn(OTP, out)
            self.assertIn("not printed", out)


if __name__ == "__main__":
    unittest.main()
