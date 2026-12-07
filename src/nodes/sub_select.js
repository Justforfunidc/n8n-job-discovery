// n8n Code node "Select Submissions" (run once for all items) — Job Application Submission
// Status flow (statuses marked * are set ONLY by the user in the Sheet; the workflow never sets them):
//   approved*      -> verified recipient?  yes: PREVIEW (identical e-mail + attachments) to the candidate's own
//                                               address -> preview_sent (+ email_fp in notes)
//                                          no : portal_required (later browser-based submission)
//   send_approved* -> content fingerprint unchanged since the preview? yes: 'sending' -> send -> submitted (+date)
//                                                                         no : back to approved (new preview)
//   sending        -> left over from an interrupted run: never resent -> check_sent (verify the Sent folder)
// (Gmail drafts are not used: the existing credentials have no draft permission.)

const LIMIT = 10;
const TEST_MODE = false;          // test variant: up to LIMIT prepared rows; every e-mail goes to OWN_ADDRESS; no Sheet writes
const OWN_ADDRESS = '';           // candidate's own address (deploy-time), receives previews
const EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;
const str = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const last = (notes, re) => { const m = [...str(notes).matchAll(re)].pop(); return m ? m[1] : ''; };

// Fingerprint of what would be sent (recipient, subject, body, attachment ids). FNV-1a 32 + length.
function fp(s) {
  const t = String(s || '').replace(/\r\n/g, '\n').trim();
  let h = 0x811c9dc5;
  for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return `${h.toString(16).padStart(8, '0')}-${t.length}`;
}
const emailFp = (to, letter, att) => fp(`${to.toLowerCase()}\n${att}\n${String(letter).replace(/\r\n/g, '\n').trim()}`);

const out = [];
for (const item of $input.all()) {
  const r = item.json || {};
  const status = str(r.application_status);
  const letter = str(r.cover_letter);
  const att = last(r.notes, /attachments=([A-Z_,]+)/g);
  const base = { job_key: str(r.job_key), title: str(r.title), company: str(r.company), existing_notes: str(r.notes),
                 status, cover_letter: letter, attachments: att, own_address: OWN_ADDRESS };
  const closed = str(r.job_availability) === 'closed_confirmed' || ['expired', 'removed'].includes(str(r.job_check));

  if (TEST_MODE) {
    if (!['awaiting_approval', 'needs_review'].includes(status) || !letter) continue;
    out.push({ json: { ...base, action: 'preview', recipient: OWN_ADDRESS, recipient_source: 'test (own address)',
                       email_fp: emailFp(OWN_ADDRESS, letter, att), test: true } });
    continue;
  }
  if (status === 'sending') {
    if (!/check_sent/.test(str(r.notes))) out.push({ json: { ...base, action: 'flag', new_status: 'check_sent',
      note: 'previous send was interrupted; check the Gmail Sent folder (not resent)' } });
    continue;
  }
  if (!['approved', 'send_approved'].includes(status)) continue;
  if (closed) { out.push({ json: { ...base, action: 'flag', new_status: 'needs_review', note: 'vacancy reported closed/removed; not sent' } }); continue; }
  if (!letter) { out.push({ json: { ...base, action: 'flag', new_status: 'needs_review', note: `${status} but no letter` } }); continue; }

  const to = str(r.application_email);
  if (!EMAIL.test(to)) {
    out.push({ json: { ...base, action: 'flag', new_status: 'portal_required',
      note: 'no verified application e-mail; apply via the employer portal/job page (browser-based submission later)' } });
    continue;
  }
  const current = emailFp(to, letter, att);
  const recipientSource = str(r.application_email_source) || 'entered in sheet';
  if (status === 'approved') {
    out.push({ json: { ...base, action: 'preview', recipient: to, recipient_source: recipientSource, email_fp: current } });
  } else {
    const previewed = last(r.notes, /email_fp=([0-9a-f]{8}-\d+)/g);
    if (!previewed) out.push({ json: { ...base, action: 'flag', new_status: 'approved', note: 'send_approved without preview; a preview will be sent first' } });
    else if (previewed !== current) out.push({ json: { ...base, action: 'flag', new_status: 'approved',
      note: 'recipient, letter or attachments changed after the preview; a new preview will be sent' } });
    else out.push({ json: { ...base, action: 'send', recipient: to, recipient_source: recipientSource, email_fp: current } });
  }
}
return out.slice(0, LIMIT);
