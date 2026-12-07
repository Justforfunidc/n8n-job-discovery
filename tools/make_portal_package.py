"""Build portal application packages for browser-based submission (standard library only).

Usage:
  python -I tools/make_portal_package.py <sheet_exec.json> <job_key> [<job_key> ...]
  python -I tools/make_portal_package.py <sheet_exec.json> <job_keys.json>      (JSON list of job_keys)
    sheet_exec.json : saved n8n execution with a full sheet read ("Read Jobs"/"Read Existing Jobs"),
                      e.g. from `tools/n8n_read.py save <id> <file>` (outside the project)

For each job_key a folder  <APP_DOCS>/portal_packages/<company>_<title>/  is written (outside the project):
  Anschreiben_<Name>_<Company>.pdf   cover letter as PDF (from the saved letter; no new text generated)
  Lebenslauf_<Name>.pdf, Arbeitszeugnis_*.pdf   copies of the documents listed in notes (attachments=...)
  answers.json   structured form answers from portal_answers.json + job data; missing = null
  README.md      checklist for the assisted browser session (availability re-check, fields, uploads, missing)
Originals are only read. Nothing is sent anywhere. Console output: counts and file names only.
"""
import json
import os
import re
import shutil
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DOCS = os.environ.get("APP_DOCS") or os.path.join(os.path.dirname(ROOT), "Application_Documents")

# Helvetica glyph widths (1/1000 em) for WinAnsi; others fall back to 556.
_W = dict(zip(range(32, 127), [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667,
    611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278,
    278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556,
    333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]))
_W.update({ord(c): w for c, w in {"ä": 556, "ö": 556, "ü": 556, "Ä": 667, "Ö": 778, "Ü": 722, "ß": 611,
                                   "–": 556, "—": 1000, "„": 333, "“": 333, "”": 333, "‘": 222, "’": 222,
                                   "€": 556, "é": 556, "è": 556, "•": 350}.items()})


def text_width(s, size, bold=False):
    return sum(_W.get(ord(c), 556) for c in s) * size / 1000 * (1.06 if bold else 1.0)


def wrap(par, size, width):
    lines, cur = [], ""
    for word in par.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def pdf_str(s):
    b = s.encode("cp1252", errors="replace")
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def write_pdf(path, pages):
    """pages: list of lists of (x, y, font, size, text). A4, Helvetica / Helvetica-Bold, WinAnsi."""
    objs = []

    def add(b):
        objs.append(b)
        return len(objs)
    catalog, pages_id = add(b""), add(b"")
    f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for items in pages:
        ops = [b"BT"]
        for x, y, font, size, txt in items:
            ops.append(b"/%s %.1f Tf 1 0 0 1 %.2f %.2f Tm %s Tj" % (font.encode(), size, x, y, pdf_str(txt)))
        ops.append(b"ET")
        content = b"\n".join(ops)
        c = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595.28 841.89] "
                        b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>" % (pages_id, f1, f2, c)))
    objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    objs[pages_id - 1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = []
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + b + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, x)
    with open(path, "wb") as f:
        f.write(out)


def parse_letter(pkg, contact):
    """Split the saved package into subject, body (salutation..closing) and attachment labels."""
    t = pkg.replace("\r\n", "\n").strip()
    lines = t.split("\n")
    subject = ""
    if lines and re.match(r"^(Betreff|Subject):", lines[0], re.I):
        subject = re.sub(r"^(Betreff|Subject):\s*", "", lines.pop(0), flags=re.I).strip()
    rest = "\n".join(lines).strip()
    attachments = ""
    m = re.search(r"\n(Anlagen|Attachments):\s*(.+)$", rest)
    if m:
        attachments, rest = m.group(2).strip(), rest[:m.start()].rstrip()
    # drop the signature block (name + contact lines) that follows the closing formula
    m = re.search(r"(Mit freundlichen Grüßen|Kind regards|Best regards)\s*$", rest, re.M)
    body = rest[:m.end()].strip() if m else rest
    if not subject or len(body) < 200:
        raise ValueError("letter incomplete (subject/body)")
    return subject, body, attachments


def letter_pdf(path, subject, body, attachments, contact, company, city):
    size, lead, left, right, top = 11, 15.2, 70.9, 524.4, 790
    width = right - left
    items, y = [], top
    for i, s in enumerate([contact["name"], contact.get("city", ""), contact.get("phone", ""), contact.get("email", ""),
                           contact.get("linkedin", "")]):
        if s:
            items.append((left, y, "F2" if i == 0 else "F1", size if i == 0 else 9.5, s))
            y -= 13
    y -= 22
    for s in [company, city]:
        if s:
            items.append((left, y, "F1", size, s))
            y -= lead
    y -= 10
    d = date.today().strftime("%d.%m.%Y")
    place = f"{contact.get('city', '')}, {d}".strip(", ")
    items.append((right - text_width(place, size), y, "F1", size, place))
    y -= 2.2 * lead
    for sl in wrap(subject, size, width):
        items.append((left, y, "F2", size, sl))
        y -= lead
    y -= lead
    pages = []
    for par in re.split(r"\n\s*\n", body):
        for ln in par.split("\n"):
            for wl in wrap(ln, size, width):
                if y < 80:
                    pages.append(items)
                    items, y = [], top
                items.append((left, y, "F1", size, wl))
                y -= lead
        y -= lead * 0.6
    y -= lead * 0.4
    items.append((left, y, "F1", size, contact["name"]))
    if attachments:
        y -= 2.4 * lead
        items.append((left, y, "F2", size, "Anlagen"))
        y -= lead
        for a in [x.strip() for x in attachments.split(",") if x.strip()]:
            items.append((left, y, "F1", size, f"– {a}"))
            y -= lead
    pages.append(items)
    write_pdf(path, pages)


def slug(s):
    s = re.sub(r"\((?:\s*(?:[mwfdxi]|div|gn)\s*[/|,]?)+\)", "", s, flags=re.I)
    return re.sub(r"[^A-Za-z0-9ÄÖÜäöüß]+", "_", s).strip("_")[:40]


def build(sheet_exec, job_keys):
    rd = json.load(open(sheet_exec, encoding="utf-8"))["data"]["resultData"]["runData"]
    node = "Read Jobs" if "Read Jobs" in rd else "Read Existing Jobs"
    rows = {r["json"].get("job_key"): r["json"] for r in rd[node][0]["data"]["main"][0]}
    contact = json.load(open(os.path.join(APP_DOCS, "candidate_contact.json"), encoding="utf-8"))
    answers = json.load(open(os.path.join(APP_DOCS, "portal_answers.json"), encoding="utf-8"))
    reg = {d["id"]: d for d in json.load(open(os.path.join(APP_DOCS, "document_registry.json"), encoding="utf-8"))["documents"]}
    results = []
    for key in job_keys:
        r = rows.get(key)
        if not r:
            raise SystemExit("job_key not found in sheet snapshot")
        if not (r.get("cover_letter") or "").strip():
            raise SystemExit("row has no prepared letter")
        company, title = r.get("company", ""), r.get("title", "")
        city = (r.get("location") or "").split(",")[0].strip()
        folder = os.path.join(APP_DOCS, "portal_packages", f"{slug(company)}_{slug(title)}")
        os.makedirs(folder, exist_ok=True)
        subject, body, _ = parse_letter(r["cover_letter"], contact)
        pdf_name = f"Anschreiben_{slug(contact['name'])}_{slug(company)}.pdf"
        ids = (re.findall(r"attachments=([A-Z_,]+)", r.get("notes", "")) or [""])[-1].split(",")
        # Employer-facing attachment names (no internal CV variant names)
        att_labels = ", ".join("Lebenslauf" if reg[i]["type"] == "cv" else f"Arbeitszeugnis {reg[i].get('issuer', i)}"
                               for i in ids if i)
        letter_pdf(os.path.join(folder, pdf_name), subject, body, att_labels, contact, company, city)
        uploads = [{"slot": "Anschreiben / cover letter", "file": pdf_name}]
        for i in [x for x in ids if x]:
            d = reg[i]
            name = (f"Lebenslauf_{slug(contact['name'])}.pdf" if d["type"] == "cv" else f"Arbeitszeugnis_{i.split('_', 1)[1]}.pdf")
            shutil.copyfile(os.path.join(APP_DOCS, d["path"]), os.path.join(folder, name))
            uploads.append({"slot": "Lebenslauf / CV" if d["type"] == "cv" else "Arbeitszeugnis / Zeugnisse", "file": name})
        source = {"LinkedIn": "LinkedIn", "Indeed": "Indeed", "XING": "XING", "Stepstone": "Stepstone"}.get(r.get("platform"), None)
        fields = {k: v for k, v in answers.items() if not k.startswith("_")}
        fields.update({"how_did_you_hear": source, "job_title": title, "company": company})
        missing = sorted(k for k, v in fields.items() if v is None)
        pack = {"job_key": key, "title": title, "company": company, "job_url": r.get("job_url") or None,
                "job_availability": r.get("job_availability") or "unknown", "application_status": r.get("application_status"),
                "fields": fields, "uploads": uploads, "missing_answers": missing,
                "rules": ["re-check availability in the logged-in browser before filling",
                          "fill only fields present in the form; leave optional unknown fields empty",
                          "never create accounts, enter passwords or solve CAPTCHAs (user does)",
                          "stop before the final submit; submit only after explicit approval for this application"]}
        json.dump(pack, open(os.path.join(folder, "answers.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as f:
            f.write(f"# Portal package: {title} — {company}\n\n"
                    f"- Job: {r.get('job_url') or '(no verified URL)'}\n- Availability (last check): {pack['job_availability']}\n"
                    f"- Sheet status: {r.get('application_status')}\n\n## Uploads\n"
                    + "".join(f"- {u['slot']}: `{u['file']}`\n" for u in uploads)
                    + "\n## Missing answers (ask the candidate only if the form requires them)\n"
                    + ("".join(f"- {m}\n" for m in missing) or "- none\n")
                    + "\n## Rules\n" + "".join(f"- {x}\n" for x in pack["rules"]))
        results.append((folder, pdf_name, len(uploads), missing))
    return results


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    keys = sys.argv[2:]
    if len(keys) == 1 and keys[0].endswith(".json"):          # list of job_keys in a JSON file (safe on Windows shells)
        keys = json.load(open(keys[0], encoding="utf-8"))
    for folder, pdf, n, missing in build(sys.argv[1], keys):
        print(f"package: {os.path.basename(folder)} | {pdf} | uploads={n} | missing={missing}")
