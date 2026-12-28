// Numbers copied from the repository's result files; data.test.js fails if they drift. Not imported from
// ../results because the Docker build only sees frontend-simple/.
export const SERVED_VS_CANDIDATES = {
  columns: ['Served model', 'candidate5', 'live_wordpress', 'live_redmine'],
  gateWrong: [9, 1, 1, 1],
  rows: [
    ['False positives', 'fpr', [0.74, 0.41, 0.48, 0.41]],
    ['AI-written attacks never trained on', 'detected_zero_day', [95.22, 93.96, 93.96, 94.30]],
    ['Classic attacks caught', 'detected_classic', [98.04, 97.52, 97.91, 97.91]],
    ['Second-order attacks caught', 'detected_second_order', [99.26, 98.67, 98.52, 98.67]],
    ['Stacked queries caught, verbs seen in training', 'stacked_seen_verbs', [45, 100, 100, 100]],
    ['Stacked queries caught, verbs never in training', 'stacked_unseen_verbs', [55.38, 81.54, 84.62, 83.08]],
  ],
};

// results/compare_candidate5_live.json, as fractions
export const LIVE = [
  { app: 'WordPress', key: 'wordpress', model: 'current', name: 'Served model', fpr: 0.284, sqlmap: 0.999, ai: 1 },
  { app: 'WordPress', key: 'wordpress', model: 'candidate5', name: 'candidate5', fpr: 0.225, sqlmap: 0.993, ai: 0.989 },
  { app: 'Redmine', key: 'redmine', model: 'current', name: 'Served model', fpr: 0.371, sqlmap: 0.996, ai: 1 },
  { app: 'Redmine', key: 'redmine', model: 'candidate5', name: 'candidate5', fpr: 0.335, sqlmap: 0.977, ai: 0.989 },
];

// results/semantiguard_stacked.json, mean over five seeds
export const RECIPE = [
  { name: 'SQL-SemantiGuard', key: 'semantiguard', accuracy: 0.9928, fpr: 0.0061, zeroDay: 0.950, stacked: 0.972 },
  { name: 'SQL-BERT alone', key: 'sqlbert_alone', accuracy: 0.9922, fpr: 0.0054, zeroDay: 0.943, stacked: 0.972 },
  { name: 'Older ensemble, retrained', key: 'previous_ensemble', accuracy: 0.9827, fpr: 0.0072, zeroDay: 0.917, stacked: 0.749 },
  { name: 'ModSecurity with OWASP CRS 3.3', key: 'modsecurity_crs_3.3', accuracy: 0.7376, fpr: 0.4307, zeroDay: 0.904, stacked: 0.811 },
];

// results/csic2010.json and results/allowlist_eval.json
export const OLDER = {
  csic: { detected: 0.228, fpr: 0.033 },
  allowlist: [
    { app: 'WordPress', key: 'wordpress', before: 0.2708, after: 0.03125 },
    { app: 'Redmine', key: 'redmine', before: 0.2025, after: 0.0661 },
  ],
};
