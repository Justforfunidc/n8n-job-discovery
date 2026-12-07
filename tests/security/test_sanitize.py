"""Security regression tests for tools/sanitize.py (diagnostic output).

All sensitive values below are synthetic. Every test asserts that the secret
string cannot appear in rendered output, in any encoding.
Run:  python -I -m unittest discover -s tests/security -t .
"""
import base64
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import sanitize as S  # noqa: E402

SECRET_OTP = "OtpSecret9f8e7d6c5b4a39281706"
SECRET_MID = "MidTok3nAbCdEfGhIjKlMnOp12345"
SECRET_PATH = "PathTok3n_Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
SECRET_SESSION = "sess-4f1c9e2b7a6d5c3b"
API_KEY = "n8nApiKeyTEST_0123456789abcdefABCDEF"
JWT = ("eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9."
       + base64.urlsafe_b64encode(b'{"purp":"MagicLink","sub":"synthetic-user"}').decode().rstrip("=")
       + ".c2lnbmF0dXJlU3ludGhldGljVGVzdFZhbHVlMTIz")
ALL_SECRETS = [SECRET_OTP, SECRET_MID, SECRET_PATH, SECRET_SESSION, API_KEY, JWT]


def render(*parts, terms=()):
    return S.safe_render(*parts, terms=terms, secrets=[API_KEY])


class NoLeakMixin:
    def assertNoSecrets(self, out, extra=()):
        for s in list(ALL_SECRETS) + list(extra):
            for form in {s, quote(s, safe=""), quote(quote(s, safe=""), safe="")}:
                self.assertNotIn(form, out)
                self.assertNotIn(form.lower(), out.lower())


class TestUrlTokens(NoLeakMixin, unittest.TestCase):
    def test_query_tokens(self):
        u = (f"https://www.linkedin.com/comm/jobs/view/4123456789/?trackingId=abc&otpToken={SECRET_OTP}"
             f"&midToken={SECRET_MID}&midSig=1aBcD2eF")
        out = render(f"View job: {u}")
        self.assertNoSecrets(out)
        self.assertNotIn("4123456789", out)          # diagnostic output hides even public IDs
        self.assertIn("otpToken", out)                # parameter names stay for structure
        self.assertIn("<URL www.linkedin.com/comm/jobs/view/<ID>/", out)

    def test_path_tokens(self):
        for u in (f"https://click.stepstone.de/f/a/{SECRET_PATH}~~/AAAmIhA~/{SECRET_PATH}x~",
                  f"https://cts.indeed.com/v3/{SECRET_PATH}/{SECRET_PATH}",
                  f"https://www.xing.com/m/{SECRET_PATH}",
                  "https://de.linkedin.com/comm/in/jane-q-public-synthetic?x=1"):
            out = render(u)
            self.assertNoSecrets(out)
            self.assertNotIn("jane-q-public", out)

    def test_html_encoded_urls(self):
        h = (f'<a href="https://de.indeed.com/rc/clk/dl?jk=0123456789abcdef&amp;tk={SECRET_MID}'
             f'&amp;otpToken={SECRET_OTP}">x</a> &lt;https://x.example/?session_id={SECRET_SESSION}&gt;'
             f' https&#58;//www.xing.com/m/{SECRET_PATH}')
        out = render(h)
        self.assertNoSecrets(out)
        self.assertNotIn("0123456789abcdef", out)

    def test_nested_redirect_urls(self):
        inner = f"https://www.stepstone.de/job/12345/?token={SECRET_OTP}"
        once = quote(inner, safe="")
        twice = quote(once, safe="")
        for u in (f"https://click.example.com/r?u={once}",
                  f"https://click.example.com/r?u={twice}",
                  f"see {once} and {twice}"):
            out = render(u)
            self.assertNoSecrets(out)

    def test_magic_login_link(self):
        u = (f"https://www.stepstone.de/v2/magiclink/exchange?magicLink={JWT}"
             "&returnUrl=%2Fjob%2F14000000%2Fapplication%2Fredirection%3Fsource%3Dx&offer_position=1")
        out = render(u)
        self.assertNoSecrets(out)
        self.assertNotIn("eyJ", out)
        # magic link in free text and in key=value form
        out = render(f"magicLink={JWT} and bare {JWT}")
        self.assertNoSecrets(out)


class TestFieldsAndSecrets(NoLeakMixin, unittest.TestCase):
    def test_unexpected_sensitive_fields(self):
        obj = {"title": "Werkstudent IT (m/w/d)",
               "apiKey": API_KEY, "Authorization": f"Bearer {SECRET_MID}",
               "nested": {"sessionId": SECRET_SESSION, "cookie": f"sid={SECRET_SESSION}",
                          "list": [{"refresh_token": SECRET_OTP}, f"otp={SECRET_OTP}"]},
               "html": f"<a href='https://x.example/?t={SECRET_PATH}'>", "text": "raw body",
               "headers": {"x": SECRET_MID}, "note": f"token: {SECRET_PATH}"}
        out = render(obj)
        self.assertNoSecrets(out)
        self.assertIn("Werkstudent IT", out)
        self.assertIn("<OMITTED", out)
        self.assertNotIn("raw body", out)

    def test_known_secret_from_env(self):
        old = os.environ.get("N8N_API_KEY")
        os.environ["N8N_API_KEY"] = API_KEY
        try:
            out = S.safe_render(f"key is {API_KEY}", {"v": API_KEY})
            self.assertNotIn(API_KEY, out)
        finally:
            if old is None:
                del os.environ["N8N_API_KEY"]
            else:
                os.environ["N8N_API_KEY"] = old

    def test_identity_terms_and_emails(self):
        data = {"to": {"value": [{"address": "jane.quartermaine@example.org", "name": "Jane Quartermaine"}]}}
        terms = S.learn_identity(data)
        out = render("Hi Jane, mail jane.quartermaine@example.org / profile Quartermaine", terms=terms)
        self.assertNotIn("Jane", out)
        self.assertNotIn("Quartermaine", out)
        self.assertNotIn("@example.org", out)

    def test_bearer_and_jwt_free_text(self):
        out = render(f"Authorization: Bearer {SECRET_MID}; jwt {JWT}")
        self.assertNoSecrets(out)

    def test_timestamps_are_kept(self):
        t = "updated=2026-11-03T22:13:11.603Z start=2026-12-02T17:23:31.086Z"
        self.assertEqual(render(t), t)

    def test_german_text_is_kept(self):
        t = "Kraftfahrzeugteilehandelsbranche Sachbearbeiter:in (m/w/d) Berlin, author: Bob, inside"
        self.assertEqual(render(t), t)


class TestFailClosed(unittest.TestCase):
    def test_assert_clean_detects_residue(self):
        for bad in ("https://example.com/x", f"otpToken={SECRET_OTP}", JWT, "user@example.org",
                    "abc " + SECRET_PATH, API_KEY):
            with self.assertRaises(S.SanitizationError):
                S.assert_clean(bad, secrets=[API_KEY])

    def test_safe_print_suppresses_everything_on_failure(self):
        original = S.sanitize_text
        S.sanitize_text = lambda s, *a, **k: s          # simulate a broken sanitizer
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                S.safe_print(f"https://x.example/?otpToken={SECRET_OTP}", secrets=[])
        finally:
            S.sanitize_text = original
        self.assertEqual(cm.exception.code, 3)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn(SECRET_OTP, err.getvalue())
        self.assertIn("suppressed", err.getvalue())

    def test_long_output_is_truncated(self):
        out = render({"description": "word " * 500})
        self.assertLess(len(out), 600)


if __name__ == "__main__":
    unittest.main()
