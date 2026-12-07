"""Generate the INVENTED sample fixtures in tests/fixtures/ (standard library only).

All companies, job titles, job IDs, names and tracking values below are made up. They only imitate the
plain-text layout of LinkedIn / Indeed / XING / Stepstone job-alert e-mails, which is what the
"Clean & Extract" Code node parses. Tracking values use the SYNTH... marker that the security
tests (tests/security/fixture_scan.py) accept as synthetic.

Real alert e-mails can be turned into fixtures with tools/make_fixtures.py (sanitizer) - keep such
files private; they still contain real vacancies and layout details of your own mailbox.

Usage: python -I tools/make_sample_fixtures.py
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "fixtures")
SOURCE = "invented sample data (tools/make_sample_fixtures.py)"

LI_TRACK = ("?trackingId=SYNTHQxxxxxxxxxxxxxxxx%3D%3D&refId=SYNTHQxxxxxxxxxxxxxxxx%3D%3D"
            "&midToken=SYNTHQxxxxxxxx&midSig=SYNTHQxxxxxxxx&eid=SYNTHQ-xxxxxxxx-xx&otpToken=SYNTHQxxxxxxxxxxxxxxxxxxxx")
LI_SEP = "\n---------------------------------------------------------\n\n"
IN_TRACK = "&from=ja&tk=SYNTHQxxxxxxxxxx&alid=SYNTHQxxxxxxxxxxxxxxxxxx&tmtk=SYNTHQxxxxxxxxxx"
IN_AD = ("https://de.indeed.com/pagead/clk/dl?from=SYNTHQ_xxxxxxxxxx&mo=r&ad=SYNTHQxxxxxxxxxxxx"
         "&xkcb=SYNTHQxxxxxxxxxxxx&camk=SYNTHQxxxxxxxx%3D%3D")
SS_CLICK = "https://click.stepstone.de/f/a/SYNTHPxxxxxxxxxxxxxxxx~~/SYNTHPx~/SYNTHPxxxxxxxxxxxxxxxxxxxxxxxx"
XING_M = "https://www.xing.com/m/SYNTHXM0xxx-xxxxxxxx"


def html_of(text):
    """Minimal HTML part (the parser only reads `text`; HTML is kept for the input shape)."""
    body = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>\n")
    return f'<html lang="de"><head><meta charset="utf-8"></head><body><div class="alert">{body}</div></body></html>'


def fixture(fid, platform, template, sender, subject, text, ids, jobs):
    return {"fixture_id": fid, "platform": platform, "template": template, "sender": sender,
            "subject": subject, "date": "2026-01-15", "source": SOURCE, "email_id": f"fixture-{fid}",
            "text": text, "html": html_of(text), "public_job_ids": ids, "observed_llm_jobs": jobs}


def job(title, company, location):
    return {"title": title, "company": company, "location": location}


def linkedin(fid, query, items):
    """items: (title, company, location, job_id, extra_line_or_None)"""
    blocks = []
    for title, company, loc, jid, extra in items:
        lines = [title, company, loc, ""] + ([extra] if extra else []) + [
            f"View job: https://www.linkedin.com/comm/jobs/view/{jid}/{LI_TRACK}"]
        blocks.append("\n".join(lines))
    text = (f"Your job alert for {query} in Berlin\n{len(items)} new jobs match your preferences.\n\n"
            + LI_SEP.join(blocks) + LI_SEP
            + "See all jobs on LinkedIn: https://www.linkedin.com/comm/jobs/search?keywords=SYNTHQxxxx&eid=SYNTHQxxxx\n\n"
            + "This email was intended for Max Mustermann (Student). Learn why we included this: "
              "https://www.linkedin.com/help/linkedin/answer/SYNTHQxxxx\n")
    first = items[0]
    return fixture(fid, "linkedin", "job_alert", "jobalerts-noreply@linkedin.com",
                   f"{first[1]} {first[0]} and {len(items) - 1} other jobs you may be interested in", text,
                   {"linkedin": [i[3] for i in items]}, [job(i[0], i[1], i[2]) for i in items])


def build():
    fx = []

    # LinkedIn 01: gender markers, hybrid location, three verified public job IDs.
    fx.append(linkedin("linkedin_job_alert_01", "werkstudent it", [
        ("Werkstudent IT-Support (m/w/d)", "Musterkunde GmbH", "Berlin", "9000000101", "3 school alumni"),
        ("Working Student Process Automation (f/m/x)", "Beispiel Software AG", "Berlin (Hybrid)", "9000000102", None),
        ("Werkstudent*in ERP & Business Applications", "Spreeblick Handel GmbH", "Berlin", "9000000103", "Actively recruiting"),
    ]))
    # LinkedIn 02: two CONSECUTIVE vacancies with the IDENTICAL title at different companies
    # (regression scenario for the reference check in restore_source_metadata.js).
    fx.append(linkedin("linkedin_job_alert_02", "werkstudent systemadministration", [
        ("Werkstudent Systemadministration (m/w/d)", "Havelblick Systemhaus GmbH", "Berlin", "9000000201", None),
        ("Werkstudent Systemadministration (m/w/d)", "Kiezdaten UG", "Potsdam", "9000000202", "Be an early applicant"),
    ]))

    # Indeed match: one sponsored vacancy WITHOUT a public job key -> no URL may be produced.
    t = ("Guten Tag,\n\nIhr Profil könnte zu dieser Stelle passen. Sehen Sie sich die Stelle an, wenn Sie interessiert sind.\n\n"
         "Bürokraft Auftragsbearbeitung (m/w/d)\nBeispiel Handel GmbH\nBerlin\nAnstellungsart: Teilzeit\nArbeitsort: Büro\n\n"
         f"Job anzeigen: {IN_AD}\n\n"
         "Möchten Sie mehr Job-Vorschläge wie diesen erhalten?\nNein: https://cts.indeed.com/SYNTH/SYNTHPxxxxxxxxxxxxxxxx\n")
    fx.append(fixture("indeed_match_01", "indeed", "match", "donotreply@match.indeed.com",
                      "Bürokraft Auftragsbearbeitung (m/w/d) bei Beispiel Handel GmbH", t, {},
                      [job("Bürokraft Auftragsbearbeitung (m/w/d)", "Beispiel Handel GmbH", "Berlin")]))

    # Indeed alert: two vacancies with public job keys, one sponsored without.
    t = ("Indeed Job-Benachrichtigung\n3 werkstudent it Jobs in Berlin\n\n"
         "Passende Ergebnisse auf Indeed anzeigen: https://de.indeed.com/jobs?q=werkstudent+it&l=Berlin&alid=SYNTHQxxxxxxxxxxxx&tmtk=SYNTHQxxxxxxxxxx\n\n\n"
         "Werkstudent IT-Administration (m/w/d)\nNordlicht Systemhaus GmbH - Berlin\n"
         "Betreuung von Windows-Clients und Microsoft 365 im Team.\nGerade geschaltet\n"
         f"https://de.indeed.com/rc/clk/dl?jk=0000000000000a01{IN_TRACK}\n\n"
         "Studentische Aushilfe Datenpflege (m/w/d)\nExample Retail GmbH - Berlin-Mitte\n"
         "Pflege von Artikelstammdaten im ERP-System.\nVor 2 Tagen geschaltet\n"
         f"https://de.indeed.com/rc/clk/dl?jk=0000000000000b02{IN_TRACK}\n\n"
         "Mitarbeiter Helpdesk (m/w/d) Teilzeit\nMuster Service GmbH - Berlin\nGesponsert\n"
         f"{IN_AD}\n\n"
         "Geben Sie diese E-Mail nicht weiter: https://de.indeed.com/SYNTHQxxxx\n")
    fx.append(fixture("indeed_jobalert_01", "indeed", "jobalert", "donotreply@jobalert.indeed.com",
                      "Werkstudent IT-Administration (m/w/d) bei Nordlicht Systemhaus GmbH und 2 weitere neue Jobs", t,
                      {"indeed": ["0000000000000a01", "0000000000000b02"]},
                      [job("Werkstudent IT-Administration (m/w/d)", "Nordlicht Systemhaus GmbH", "Berlin"),
                       job("Studentische Aushilfe Datenpflege (m/w/d)", "Example Retail GmbH", "Berlin-Mitte"),
                       job("Mitarbeiter Helpdesk (m/w/d) Teilzeit", "Muster Service GmbH", "Berlin")]))

    # XING: vacancy links are tracking-only redirects ("=> ...") -> no public URL.
    t = (f"View message in browser: {XING_M}gA\n\n\nXING\n\n~~~~~~~~~~~~~~~~~~~~\n\nHi Max,\n"
         "Here are new jobs for your search alert\n\n~~~~~~~~~~~~~~~~~~~~\n\n----------------------------------------\n\n"
         f"Sachbearbeiter:in Auftragsmanagement (w/m/d)\n=> {XING_M}gK\n\nMuster Logistik GmbH\nBerlin\n\nPart-time\n\n"
         "----------------------------------------\n\n----------------------------------------\n\n"
         f"Werkstudent IT-Service (m/w/d)\n=> {XING_M}gL\n\nBeispiel Energie GmbH\nPotsdam\n\nPart-time\n\n"
         "----------------------------------------\n\n"
         f"Show all search results: {XING_M}gZ\n")
    fx.append(fixture("xing_search_results_01", "xing", "search_results", "jobs@mail.xing.com",
                      "2 new job ads for your search alert: Werkstudent in Berlin", t, {},
                      [job("Sachbearbeiter:in Auftragsmanagement (w/m/d)", "Muster Logistik GmbH", "Berlin"),
                       job("Werkstudent IT-Service (m/w/d)", "Beispiel Energie GmbH", "Potsdam")]))

    # Stepstone recommendation: one vacancy, click-tracking link only.
    t = ("Hi Max - it's a match!\n\nBased on your profile and recent search activity, this job looks like a great fit for you.\n\n"
         "Sachbearbeitung Auftragsabwicklung (m/w/d)\nBeispiel Logistik GmbH\n"
         "10115 Berlin Feste Anstellung Teilzeit  3 days ago\n"
         f"{SS_CLICK}1\n\n"
         f"See all matching jobs: {SS_CLICK}9\n")
    fx.append(fixture("stepstone_recommendation_01", "stepstone", "recommendation", "info@jobagent.stepstone.de",
                      "Max, our recommendation: Sachbearbeitung Auftragsabwicklung (m/w/d)", t, {},
                      [job("Sachbearbeitung Auftragsabwicklung (m/w/d)", "Beispiel Logistik GmbH", "10115 Berlin")]))

    # Stepstone matches list: truncated titles ("...") and the same vacancy listed twice.
    def ss(title, company, loc, n):
        return (f"Good Fit\n\n\n{title}\n{SS_CLICK}{n}\n{company}\n{loc}\n\nStudentenjobs, Werkstudent\nTeilzeit\n\n\n\n")
    t = ("Check out your latest matches...\n-------------------------------------------------\n\nHi Max,\n\n"
         "We found these new jobs that match your search for Werkstudent, Berlin.\n\n\n"
         + ss("Werkstudent Kundenservice und Auftragsbearbeit...", "Musterkunde GmbH", "Berlin", 2)
         + ss("Werkstudent*in (m/w/d) IT-Inventarisierung", "Beispiel Immobilien GmbH", "Berlin", 3)
         + ss("Werkstudent Kundenservice und Auftragsbearbeit...", "Musterkunde GmbH", "Berlin", 4)
         + f"See all matching jobs: {SS_CLICK}8\n\nTerms of use: {SS_CLICK}7\n")
    fx.append(fixture("stepstone_matches_list_01", "stepstone", "matches_list", "info@jobagent.stepstone.de",
                      "Musterkunde GmbH and 1 other company are looking for candidates like you", t, {},
                      [job("Werkstudent Kundenservice und Auftragsbearbeitung (m/w/d)", "Musterkunde GmbH", "Berlin"),
                       job("Werkstudent*in (m/w/d) IT-Inventarisierung", "Beispiel Immobilien GmbH", "Berlin"),
                       job("Werkstudent Kundenservice und Auftragsbearbeitung (m/w/d)", "Musterkunde GmbH", "Berlin")]))
    return fx


def main():
    manifest = []
    for f in build():
        d = os.path.join(OUT, f["platform"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f["fixture_id"] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(f, fh, ensure_ascii=False, indent=1)
        manifest.append({"fixture_id": f["fixture_id"], "platform": f["platform"], "template": f["template"],
                         "public_job_ids": sum(len(v) for v in f["public_job_ids"].values())})
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print(f"{len(manifest)} invented fixtures written to {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
