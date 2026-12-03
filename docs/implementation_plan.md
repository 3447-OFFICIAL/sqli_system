# Plan: build SQL-SemantiGuard and measure it

## Ground rule on results

Build the paper's method, then report what a held-out test set gives. No hardcoded metrics, no tuning on test data. The paper's figures are a comparison column, not a target to force. Binary SQLi detection in the high 90s is plausible, but is not promised, and the baseline, ablation, zero-day and latency figures may come out quite differently. The paper, report and slides are then updated from one generated results file.

## Phases (each ends with a check that runs)

| # | Work | Done when |
|---|---|---|
| 0 | Python 3.11 venv; PyTorch build that lists `sm_120` in `torch.cuda.get_arch_list()`; dataset copied to `data/` (git-ignored) and the 83 duplicates removed; current pipeline **retrained from scratch for each seed** (never score the shipped `saved_models/` on a new split: they were trained on rows from this CSV); `eval.py` reporting accuracy, F1, AUC, FPR over 5 seeds | Real baseline table for the current models |
| 1 | Fix defects 1-4: disable IMD until it has a profile; compute comment/encoding features on raw text; word-boundary rules | A small test file fails before, passes after |
| 2 | Dataset: the CSV + SecLists / sqlmap payloads; the paper's 12 mutations; second-order set; LLM-generated set (record the real model); extra benign SQL to remove the length/`SELECT` shortcut. Split by seed payload *before* mutating | Stats report; zero seed overlap between splits; real counts, not forced to 54,000 |
| 3 | sqlparse AST features (decide the exact 19) | Unit tests on known queries |
| 4 | SQL-BERT: MLM on whatever SQL corpus is actually assembled (report its size), then intent head and 128-d projection. Intent labels are weak labels from statement type and attack rules, stated as such | Held-out intent F1; ablation against plain BERT |
| 5 | Endpoint traffic generator, GMM with BIC, JSD-based IMD, cold-start fallback below 500 samples | IMD separates held-out in-profile from out-of-profile queries (AUC) |
| 6 | 12 context features. Sessions are simulated and generated **independently of the label**; geolocation stays neutral without a real feed | Every result using them is marked "simulated context" |
| 7 | LightGBM on the 160-d vector, fusion with BERT; weights and threshold chosen on validation only | Test metrics, 5 seeds |
| 8 | Baselines (signature rules, ModSecurity CRS in Docker, RF, LSTM, LightGBM only, no-IMD), ablation, CSIC 2010 cross-test. Burp Pro set only if you have a licence | One script writes all tables and ROC/latency figures |
| 9 | MySQL query proxy with circuit breaker and Redis; endpoint/session passed as a SQL comment tag (small app change, documented) | Real queries blocked end to end; median and p99 measured on this GPU and CPU |
| 10 | Connect API and dashboard to the new model; update paper, report, slides, README; replace bad references | Every number in the documents appears in the results file |

Phases 0-2 come first. 3-8 are the research core. 9-10 are delivery.

## Improvements beyond the paper

- AMNESIA-style query-skeleton allow-list per endpoint: cheap baseline and extra signal.
- Cluster repeated outliers (JICS idea) to surface attack campaigns.
- Calibrate probabilities before fusion.
- ONNX / quantised SQL-BERT for CPU-only latency.
- Security basics (defect 5), whenever you want them.

## Needed from you

1. Is `E:\ML\ML PROJECT\SQL_Dataset.csv` your training data, and did you run the paper's experiments anywhere else?
2. Permission to create the venv and download: `requirements.txt` packages plus `sqlparse` and CUDA PyTorch (several GB), `bert-base-uncased` and `codebert-base` (about 0.5 GB each), SecLists and sqlmap payload files, CSIC 2010, and later Docker images for MySQL, Redis and ModSecurity CRS. Sizes are estimates.
3. Agreement that the documents will carry the measured numbers.
