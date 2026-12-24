import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { LIVE, OLDER, RECIPE, SERVED_VS_CANDIDATES } from './data.js';

const file = (name) => readFileSync(new URL(`../../../results/${name}`, import.meta.url), 'utf8');
const json = (name) => JSON.parse(file(name));
const near = (actual, expected, within, what) => assert.ok(Math.abs(actual - expected) <= within, `${what}: ${actual} is not ${expected}`);

test('served and candidate figures match the comparison files', () => {
  const sections = {};
  for (const block of `${file('compare_candidate5.txt')}\n${file('compare_per_app.txt')}`.split('== ').slice(1)) {
    sections[block.split(' ')[0].split('/').pop()] = block;
  }
  ['semantiguard', 'candidate5', 'live_wordpress', 'live_redmine'].forEach((model, column) => {
    const block = sections[model];
    assert.equal(Number(block.match(/gate: (\d+) of 18/)[1]), SERVED_VS_CANDIDATES.gateWrong[column], `${model} gate`);
    for (const [, key, values] of SERVED_VS_CANDIDATES.rows) {
      near(Number(block.match(new RegExp(`\\n\\s+${key}\\s+([\\d.]+)`))[1]), values[column], 0.005, `${model} ${key}`);
    }
  });
});

test('live capture, five-seed and older figures match the result files', () => {
  const live = json('compare_candidate5_live.json');
  for (const row of LIVE) {
    const source = live[row.key][row.model];
    near(source.fpr_distinct, row.fpr, 0.0005, `${row.key} fpr`);
    near(source.detected_sqlmap, row.sqlmap, 0.0005, `${row.key} sqlmap`);
    near(source.detected_ai_written, row.ai, 0.0005, `${row.key} ai`);
  }
  const mean = json('semantiguard_stacked.json').mean_std;
  for (const row of RECIPE) {
    near(mean[row.key].accuracy[0], row.accuracy, 0.00005, `${row.key} accuracy`);
    near(mean[row.key].fpr[0], row.fpr, 0.00005, `${row.key} fpr`);
    near(mean[row.key].detected_zero_day[0], row.zeroDay, 0.0005, `${row.key} zero day`);
    near(mean[row.key].detected_stacked[0], row.stacked, 0.0005, `${row.key} stacked`);
  }
  near(json('csic2010.json').systems.semantiguard.detected, OLDER.csic.detected, 0.0005, 'csic detected');
  near(json('csic2010.json').systems.semantiguard.fpr, OLDER.csic.fpr, 0.0005, 'csic fpr');
  const allow = json('allowlist_eval.json');
  for (const row of OLDER.allowlist) {
    near(allow[row.key].frozen_model_only.benign_fpr, row.before, 0.00005, `${row.key} before`);
    near(allow[row.key].allowlist_plus_frozen.benign_fpr, row.after, 0.00005, `${row.key} after`);
  }
});
