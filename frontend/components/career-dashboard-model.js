/** Counts describe stored preparation records, never inferred application outcomes. */
export function careerCounts(jobs=[]) {
  const rows=Array.isArray(jobs)?jobs:[];
  const linked=key=>new Set(rows.flatMap(row=>Array.isArray(row[key])?row[key].filter(id=>typeof id==='string'&&id):[])).size;
  return [rows.length,linked('interview_ids'),rows.filter(row=>!!row.plan_id).length,linked('job_ids')];
}
