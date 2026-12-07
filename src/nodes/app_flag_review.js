// n8n Code node "Flag Missing Identity" (run once for each item) — Job Application Preparation
// Items that get no letter: cross-platform duplicates (status 'duplicate') and jobs without title or
// company ('needs_review'). Only empty-status rows reach this node, so no user status is overwritten.
const now = new Date().toISOString().slice(0, 16);
const dup = $json.duplicate_of;
const note = dup
  ? `duplicate ${now}: same vacancy as ${dup} (matched by ${$json.duplicate_reason}); no letter prepared`
  : `flagged ${now} | review: ${($json.review_flags || []).join(', ')}`;
return {
  json: {
    job_key: $json.job_key,
    application_status: dup ? 'duplicate' : 'needs_review',
    cv_version: '',
    cover_letter: '',
    notes: [$json.existing_notes || '', note].filter(Boolean).join(' | '),
  },
};
