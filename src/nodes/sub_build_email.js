// n8n Code node "Build Email" / "Build Final Email" (run once for each item) — Job Application Submission
// Builds subject/body from the saved package and attaches the selected CV + Arbeitszeugnisse listed in
// notes (attachments=...). Documents are embedded at deploy time from document_registry.json
// (DOCS = { id: { fileName, mimeType, b64 } }); the project copy contains none.
// PREVIEW = true: e-mail goes to the candidate's own address with a review header; otherwise the final e-mail.

const DOCS = {};
const PREVIEW = true;
const TEST_MODE = false;

const s = $('Select Submissions').item.json;
const pkg = String(s.cover_letter || '').replace(/\r\n/g, '\n').trim();
const lines = pkg.split('\n');
let subject = '';
if (/^(Betreff|Subject):/i.test(lines[0] || '')) subject = lines.shift().replace(/^(Betreff|Subject):\s*/i, '').trim();
const body = lines.join('\n').trim();
if (!subject || body.length < 200) throw new Error(`package for ${s.job_key} is incomplete (subject/body)`);
if (!s.own_address) throw new Error('own address missing (deploy-time setting)');

const ids = String(s.attachments || '').split(',').map((x) => x.trim()).filter(Boolean);
const missing = ids.filter((id) => !DOCS[id]);
if (!ids.length || missing.length) throw new Error(`attachments missing for ${s.job_key}: ${missing.join(',') || 'none listed'}`);
const names = ids.map((id) => DOCS[id].fileName);

let to = s.recipient, mailSubject = subject, mailBody = body;
if (PREVIEW) {
  to = s.own_address;
  mailSubject = `[VORSCHAU – nicht an Arbeitgeber gesendet] ${subject}`;
  mailBody = [
    'VORSCHAU deiner Bewerbung – diese E-Mail ging nur an dich.',
    `Empfänger (Arbeitgeber): ${s.recipient} (Quelle: ${s.recipient_source})`,
    `Betreff: ${subject}`,
    `Anlagen: ${names.join(', ')}`,
    `Stelle: ${s.title} – ${s.company}`,
    `Prüfkennung: ${s.email_fp}`,
    'Zum Senden: in der Tabelle application_status auf "send_approved" setzen. Änderungen am Anschreiben,',
    'Empfänger oder an den Anlagen erzeugen automatisch eine neue Vorschau.',
    '',
    '------------------------------------------------------------',
    '',
    body,
  ].join('\n');
}
if (TEST_MODE && to !== s.own_address) throw new Error('test mode: every e-mail must go to the own address');

const binary = {};
ids.forEach((id, i) => {
  binary[`att_${i}`] = { data: DOCS[id].b64, mimeType: DOCS[id].mimeType || 'application/pdf', fileName: DOCS[id].fileName };
});
return { json: { job_key: s.job_key, to, subject: mailSubject, body: mailBody,
                 attachment_props: Object.keys(binary).join(','), attachment_names: names }, binary };
