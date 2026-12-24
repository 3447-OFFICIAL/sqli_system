# Hardening plan (started 2026-12-24, branch fix/harden-and-complete)

Goal: the MySQL proxy is the product; the dashboard shows what it decides.
Backups of the git-ignored models and data: `data/backup_2026-12-24/`. Tests and API runs use a temp `DATABASE_URL`.

| Step | Work | Done when |
|---|---|---|
| 1 | Comment stripping only on real comments of real statements, never after decoding; multi-statements off; per-statement cost cap, bounded queue, breaker counts model failures only | `tests.test_bypass` passes; stacked DROP and hidden sleep refused against real MySQL |
| 2 | `--mode observe\|block`, `--strict`; proxy decisions written to a `decisions` table; API tails it to the dashboard; retention; review queue | a proxy decision appears on the dashboard stream |
| 3 | Model manifest, absolute model path, fail start-up without a model (`AEGIS_DETECTOR=ensemble` to opt out), `/healthz`, non-blocking `/predict`, serve the built dashboard, remove the dead CodeBERT layer | tests; container start |
| 4 | Dashboard: idle/loading/error/result states, real health, decider, scores, filters, endpoint selector, review | `node --test`, lint, build, browser check |
| 5 | Promotion gate, stacked-query training rows, five-seed evaluation, per-app retraining; candidates never overwrite the live model | gate result reported; README from result files only |
| 6 | Remove demonstrably dead code; report ablation evidence; 160-feature design unchanged | tests |

## Promotion gate (fixed before any training)

A candidate replaces the current model only if all hold:
1. Every statement in `semantiguard/gate.py` ATTACKS is refused, and every BENIGN one allowed.
2. Benchmark (seed 0, same test rows): false positives <= current + 0.5 points; zero-day detection >= current - 2 points; accuracy >= current - 0.3 points.
3. Live captures (per app, five folds): reported next to the current numbers; never described as improved unless both false positives and detection say so.

## Backend round two (2026-12-24)

Measured first: 87 % (WordPress) and 80 % (Redmine) of captured executions repeat an earlier statement exactly.

1. Untagged statements (and the API's hand checks) are judged on their text alone: no shared "anonymous" history.
   Session store bounded.
2. Exact-statement verdict cache (`--cache-size`, 0 = off): untagged statements and completed model verdicts only,
   never busy / timeout / rules / too large. Looked up after allow-list and strict, before the circuit breaker.
3. `/token`: 5 failed logins per client per minute, then 429.
4. Proxy logs its counters (cache hits, busy, dropped events, breaker) once a minute.
5. Load test through the real proxy and MySQL; add micro-batching only if cache misses still queue.

Result: cache misses still queued (p99 1.4 s at 64 clients), so micro-batching was added: 32 statements / 8,000
characters on GPU, 8 / 2,000 on CPU (32 did not finish inside the timeout there). A statement that breaks the model
fails alone.
