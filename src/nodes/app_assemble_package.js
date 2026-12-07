// n8n Code node "Assemble Package" (run once for each item) — Job Application Preparation
// Validates the DeepSeek output, inserts contact details LOCALLY (never sent to DeepSeek)
// and sets the status. Nothing is sent to employers.

const CONTACT = {"name": "__NAME__", "city": "__CITY__", "email": "__EMAIL__", "phone": "__PHONE__", "linkedin": "__LINKEDIN__"};
const CV_FILES = { A: 'Lebenslauf IT-Support', B: 'Lebenslauf Automatisierung', C: 'Lebenslauf Verwaltung' };
// Supporting documents (ids/labels/relevance only; injected at deploy time from document_registry.json).
const DOCS = [];

const job = $('Select Jobs').item.json;
const out = $json.output || {};
const flags = [...(job.review_flags || [])];

const cv = ['A', 'B', 'C'].includes(out.cv_version) ? out.cv_version : null;
if (!cv) flags.push('cv_version_invalid');
if (out.insufficient_information === true) flags.push('llm_insufficient_information');
const language = out.language === 'en' ? 'en' : 'de';

// The model must not produce contact data, links or placeholders; strip them defensively.
let letter = String(out.letter || '');
if (/\[[^\]]{2,40}\]|\{\{|__/.test(letter)) flags.push('placeholder_removed');
if (/\b0\d{2,4}[ \/-]?\d{5,}\b/.test(letter)) flags.push('phone_like_text');
letter = letter
  .replace(/https?:\/\/\S+|www\.\S+/gi, '')
  .replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '')
  .replace(/\+\d[\d \/()-]{7,}\d/g, '')
  .replace(/\[[^\]]{2,40}\]/g, '')
  .replace(/[ \t]+\n/g, '\n').trim();
if (letter.length < 300) flags.push('letter_too_short');

// Generic AI wording and inflated skill claims -> manual review (checked locally, deterministic).
const GENERIC = /reizt mich (besonders|sehr)|genau hier sehe ich|mit gro(ß|ss)er begeisterung|leidenschaft|spannende herausforderung|ideale(r|n)? kandidat|perfekt(e|en)? passung|mischung aus|ich bin (fest )?(ü|ue)berzeugt|bringe ich (alles|die perfekte)|passionate|thrilled|perfect fit|dynamic team/i;
const INFLATED = /\b(routiniert|experte|expertin|umfassende[nr]? (kenntnisse|erfahrung)|fundierte[nr]? (kenntnisse|erfahrung)|tiefgehende|sehr gute kenntnisse|sicher(er|en)? umgang|proficient|expert|extensive experience)\b/i;
if (GENERIC.test(letter)) flags.push('generic_wording');
if (INFLATED.test(letter)) flags.push('inflated_skill_claim');

const subject = String(out.subject || '').replace(/[\r\n]+/g, ' ').trim()
  || (language === 'en' ? `Application: ${job.title}` : `Bewerbung als ${job.title}`);

const signature = [CONTACT.name, CONTACT.city, `${CONTACT.phone} | ${CONTACT.email}`, CONTACT.linkedin]
  .filter((s) => s && !s.includes('__')).join('\n');

// Attachments: selected CV + only the Zeugnisse relevant for it; 'medium' ones only if the ad asks.
const req = job.doc_requirements || {};
const attachments = cv ? [`CV_${cv}`] : [];
const labels = cv ? ['Lebenslauf'] : [];      // employer-facing: no internal CV variant names
for (const d of DOCS) {
  const rel = cv ? (d.relevance || {})[cv] : null;
  if (rel === 'high' || (rel === 'medium' && req.zeugnisse)) { attachments.push(d.id); labels.push(d.label); }
}
const missingDocs = [];
if (req.enrollment) missingDocs.push('Immatrikulationsbescheinigung');
if (req.transcript) missingDocs.push('Notenspiegel');
if (req.certificates) missingDocs.push('Zertifikate');
if (missingDocs.length) flags.push('missing_required_document');

const pkg = `${language === 'en' ? 'Subject' : 'Betreff'}: ${subject}\n\n${letter}\n${signature}` +
  (labels.length ? `\n\n${language === 'en' ? 'Attachments' : 'Anlagen'}: ${labels.join(', ')}` : '');
const status = flags.length ? 'needs_review' : 'awaiting_approval';

// Fingerprint of the saved letter: a later reassessment only replaces it if it is still unedited.
function letterFp(s) {
  const t = String(s || '').replace(/\r\n/g, '\n').trim();
  let h = 0x811c9dc5;
  for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return `${h.toString(16).padStart(8, '0')}-${t.length}`;
}
const today = new Date().toISOString().slice(0, 10);

return {
  json: {
    job_key: job.job_key,
    application_status: status,
    cv_version: cv || '',
    cover_letter: pkg,
    // existing (manual) notes are kept in front; the system note is appended
    notes: [job.existing_notes || '',
             `${job.reassessment ? 'reassessed with verified job details, previous letter replaced; ' : ''}prepared ${new Date().toISOString().slice(0, 16)}`,
             cv ? `CV ${cv}: ${CV_FILES[cv]}` : 'CV: choose manually',
             `attachments=${attachments.join(',') || 'none'}`, `letter_fp=${letterFp(pkg)}`,
             missingDocs.length ? `missing_docs=${missingDocs.join(',')}` : '',
             req.cover_letter_optional ? 'cover letter optional per ad' : '',
             flags.length ? `review: ${flags.join(', ')}` : '', out.review_notes ? `AI: ${out.review_notes}` : '']
      .filter(Boolean).join(' | ').slice(0, 45000),
    // for the test report only (not written to the sheet)
    title: job.title, company: job.company, language, review_flags: flags, attachments, missing_docs: missingDocs,
    used_facts: Array.isArray(out.used_facts) ? out.used_facts : [],
  },
};
