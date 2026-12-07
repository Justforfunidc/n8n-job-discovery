// n8n Code nodes of Job Application Submission (run once for each item); MODE set at build time:
//   'preview' after the preview e-mail to the own address -> preview_sent (+ email_fp in notes)
//   'sending' before the final send                       -> sending (written BEFORE sending: no resend after a crash)
//   'sent'    after the final Gmail send (onError: continue) -> submitted + application_date | check_sent
//   'flag'    portal_required / check_sent / needs_review / approved
// Output ONLY job_key, application_status, application_date (sent) and notes (existing notes kept).

const MODE = 'preview';
const now = new Date().toISOString();
const sel = $('Select Submissions').item.json;
const notes = (extra) => [sel.existing_notes || '', extra].filter(Boolean).join(' | ');
const sentOk = (r) => Boolean(r && r.id && Array.isArray(r.labelIds) && r.labelIds.includes('SENT') && !r.error);
let item;

if (MODE === 'preview') {
  if (!sentOk($json)) throw new Error(`preview e-mail for ${sel.job_key} was not confirmed by Gmail`);
  item = { job_key: sel.job_key, application_status: sel.test ? sel.status : 'preview_sent',
    notes: notes(`preview sent to own address ${now.slice(0, 16)} to=${sel.recipient} (${sel.recipient_source}) ` +
      `attachments=${sel.attachments} email_fp=${sel.email_fp} -> review, then set send_approved`) };
} else if (MODE === 'sending') {
  item = { job_key: sel.job_key, application_status: 'sending', notes: notes(`sending ${now.slice(0, 16)} email_fp=${sel.email_fp}`) };
} else if (MODE === 'sent') {
  if (sentOk($json)) {
    item = { job_key: sel.job_key, application_status: sel.test ? sel.status : 'submitted', application_date: now.slice(0, 10),
      notes: notes(`submitted ${now.slice(0, 16)} to=${sel.recipient} gmail_message_id=${$json.id} email_fp=${sel.email_fp}`) };
    if (sel.test) delete item.application_date;
  } else {
    // An error after the request may still mean Gmail sent it: never resend automatically.
    item = { job_key: sel.job_key, application_status: 'check_sent',
      notes: notes(`send not confirmed ${now.slice(0, 16)} (${String($json.error?.message || $json.error || 'no SENT label').slice(0, 120)}); ` +
        'check the Gmail Sent folder; not resent automatically') };
  }
} else {
  item = { job_key: sel.job_key, application_status: sel.new_status, notes: notes(`${sel.new_status} ${now.slice(0, 16)}: ${sel.note}`) };
}
return { json: item };
