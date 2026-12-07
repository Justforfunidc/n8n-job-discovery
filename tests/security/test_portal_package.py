"""Tests for tools/make_portal_package.py with synthetic data (temporary APP_DOCS)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

LETTER = ("Betreff: Bewerbung als Werkstudent IT\n\nSehr geehrte Damen und Herren,\n\n" + "Ich bewerbe mich gern. " * 20 +
          "\n\nMit freundlichen Grüßen\nTesty\nBerlin\n+49 000 | t@example.invalid\n\nAnlagen: Lebenslauf IT-Support, Zeugnis")


class TestPortalPackage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["APP_DOCS"] = self.tmp
        for sub in ("CV", "Certificate"):
            os.makedirs(os.path.join(self.tmp, sub))
        open(os.path.join(self.tmp, "CV", "cv_a.pdf"), "wb").write(b"%PDF-1.4 cv")
        open(os.path.join(self.tmp, "Certificate", "az.pdf"), "wb").write(b"%PDF-1.4 az")
        json.dump({"documents": [{"id": "CV_A", "type": "cv", "path": "CV/cv_a.pdf"},
                                 {"id": "AZ_X", "type": "arbeitszeugnis", "issuer": "X GmbH", "path": "Certificate/az.pdf"}]},
                  open(os.path.join(self.tmp, "document_registry.json"), "w"))
        json.dump({"name": "Testy", "city": "Berlin", "email": "t@example.invalid", "phone": "+49 000"},
                  open(os.path.join(self.tmp, "candidate_contact.json"), "w"))
        json.dump({"_note": "x", "salutation": "Herr", "degree_type": None, "grade_average": "2,0"},
                  open(os.path.join(self.tmp, "portal_answers.json"), "w"))
        self.exec = os.path.join(self.tmp, "exec.json")
        row = {"job_key": "k", "title": "Werkstudent IT (m/w/d)", "company": "ACME GmbH", "location": "Berlin, Germany",
               "platform": "LinkedIn", "cover_letter": LETTER, "notes": "prepared | attachments=CV_A,AZ_X | letter_fp=x",
               "application_status": "needs_review"}
        json.dump({"data": {"resultData": {"runData": {"Read Jobs": [{"data": {"main": [[{"json": row}]]}}]}}}},
                  open(self.exec, "w", encoding="utf-8"))
        import importlib
        import make_portal_package
        self.M = importlib.reload(make_portal_package)

    def test_package_contents(self):
        (folder, pdf, n, missing), = self.M.build(self.exec, ["k"])
        self.assertTrue(folder.startswith(self.tmp))                      # outside the project
        files = sorted(os.listdir(folder))
        self.assertEqual(files, sorted([pdf, "Lebenslauf_Testy.pdf", "Arbeitszeugnis_X.pdf", "answers.json", "README.md"]))
        raw = open(os.path.join(folder, pdf), "rb").read()
        self.assertTrue(raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF"))
        self.assertIn("Grüßen".encode("cp1252"), raw)                      # WinAnsi umlauts
        self.assertIn(b"Bewerbung als Werkstudent IT", raw)
        self.assertNotIn(b"Lebenslauf IT-Support", raw)                   # internal CV label not shown
        self.assertIn(b"Arbeitszeugnis X GmbH", raw)
        self.assertNotIn(b"t@example.invalid |", raw)                     # old signature block replaced
        a = json.load(open(os.path.join(folder, "answers.json"), encoding="utf-8"))
        self.assertEqual(missing, ["degree_type"])
        self.assertEqual(a["fields"]["how_did_you_hear"], "LinkedIn")
        self.assertNotIn("_note", a["fields"])

    def test_incomplete_letter_refused(self):
        with self.assertRaises(ValueError):
            self.M.parse_letter("Betreff: x\n\nzu kurz", {})


if __name__ == "__main__":
    unittest.main()
