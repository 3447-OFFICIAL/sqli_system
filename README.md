# 🛡️ Aegis Sentinel: AI-Powered SQLi Detection System

[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/UI-React%2019-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Build-Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![Tailwind](https://img.shields.io/badge/CSS-Tailwind%20v3-38B2AC?style=for-the-badge&logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![ML](https://img.shields.io/badge/ML-Ensemble%20AI-FF6F00?style=for-the-badge&logo=tensorflow&logoColor=white)](https://www.tensorflow.org/)

**Aegis Sentinel** is a research project on detecting SQL injection from the structure and intent of a query rather than from signatures alone.

---

## 🏛️ System Architecture

Two detectors live in this repository. The API serves **SQL-SemantiGuard** from `data/models/semantiguard`
(`AEGIS_MODEL_DIR`) and **refuses to start** if that model is missing or differs from its `manifest.json`. The older
ensemble runs only when asked for with `AEGIS_DETECTOR=ensemble`.

### SQL-SemantiGuard (`semantiguard/`)
1. Normalisation (URL / double-URL decoding, Unicode NFKC, null-byte removal; comment text is removed only from
   real comments of complete statements, so the model never sees less than the database runs).
2. 19 structural features from the `sqlparse` token stream.
3. SQL-BERT: `bert-base-uncased` with 847 added tokens, masked-language-model pre-training on 239,343 SQL
   statements, then 23 intent classes with a 128-d projection.
4. Per-endpoint Gaussian mixture profiles and Jensen-Shannon intent mismatch.
5. 12 session / HTTP context features.
6. LightGBM on the 160 features, blended 0.45 / 0.55 with SQL-BERT.

An optional AMNESIA-style query-skeleton allow-list (`semantiguard/skeleton.py`) can sit in front of the
detector for onboarded apps; it rejects high-risk patterns, comments, null bytes, and unbalanced quotes before
matching or learning a shape.

`sqlbert.encode()` uses overlapping sliding windows for statements longer than 128 tokens (keeping the most
adversarial one). `Detector.explain()` runs a single encoder pass per request.

### Older ensemble (`model/`)
A rule filter followed by six scikit-learn / boosting classifiers and a character LSTM.

---

## 🔥 The MySQL proxy (the part that protects an application)

```bash
python -m semantiguard.proxy --listen 127.0.0.1:3307 --server 127.0.0.1:3306 --mode observe
```

Point the application at port 3307. Start in `observe` mode (everything is forwarded, and what would have been
refused is recorded), review the dashboard, then switch to `--mode block`. Without `--mode` the proxy observes:
nothing is refused, so `--strict` also needs `--mode block`. `BEGIN`, `COMMIT`, `ROLLBACK`, `SET NAMES utf8mb4` (or utf8, ascii) and the version query are
passed without the model (not in `--strict`).

| Behaviour | Default | Option |
| :--- | :--- | :--- |
| Statements naming `load_file`, `outfile` or `dumpfile`, even inside a string | refused without the model | not an option |
| Multi-statement queries (`a; b`) | off in block mode, on in observe | `--allow-multi-statements` |
| Refuse shapes not learned in advance | off | `--strict --allowlist file.json` |
| Cost cap per statement (SQL-BERT windows) | 300 on GPU, 64 on CPU | `--max-windows` |
| Model timeout | 0.5 s on GPU, 2 s on CPU | `--timeout` |
| Model unavailable | refuse | `--on-failure rules` |
| Exact repeats of a statement | verdict remembered for 20,000 statements (untagged only) | `--cache-size` (0: off) |
| Statements without a `/*sg session=…*/` tag | no session history (batching can still move a borderline score) | tag them to use session history |
| Decision log | literals replaced by `?`, kept 30 days | `--events URL`, `--log-raw`, `--retention-days` |

TLS and compression between application and proxy are not supported, so run it next to the application.

## 🎨 Web UI

A public site, a demo and an operator console, built from `frontend-simple/`.

| Route | Content |
| :--- | :--- |
| `/`, `/product`, `/benchmarks` | What the project does and what was measured |
| `/demo` | Four simulated proxy decisions; needs no API or sign-in |
| `/guides`, `/guides/quickstart`, `/guides/operating-modes`, `/guides/decision-log` | Setup and operation |
| `/status`, `/login` | API, detector and decision-store check; operator sign-in |
| `/dashboard`, `/dashboard/check`, `/dashboard/system` | Overview, statement check, health and proxy evidence (sign-in) |
| `/dashboard/decisions`, `/dashboard/decisions/:id` | Live decision list and detail (sign-in) |

A "false positive" mark queues a decision for a person and never changes what is allowed. The proxy and the API must
use the same `DATABASE_URL` for proxy rows to appear. After `npm run build` (the Docker image does it), the API
serves this UI under `/app/`, so the routes above become `/app/dashboard` and so on. `/` on the API stays the
`sentinel-aegis` site. The dev server serves the UI at its root.

Five failed sign-ins from one address pause sign-in from that address for a minute. Behind a reverse proxy, set
`FORWARDED_ALLOW_IPS` to the proxy's address as the API sees it (uvicorn reads it) and have the proxy send
`X-Forwarded-For`; otherwise everyone shares the proxy's address and one guesser can pause the operator too.

The demo's rows are bundled examples (`src/demo/fixtures.js`), and the figures on `/benchmarks` are copied into
`src/benchmarks/data.js`; `npm test` fails if they differ from `results/`.

---

## 🚀 Getting Started

### Before you start: the model
The served model, SQL-SemantiGuard (~420 MB), **is private: it is not in this repository and there is no download.**
A fresh clone therefore starts in one of two ways:

* **You have the model:** copy it to `data/models/semantiguard`, or point `AEGIS_MODEL_DIR` at it.
* **You do not:** set `AEGIS_DETECTOR=ensemble` to run the older, weaker detector in `saved_models/`. It downloads
  its text encoder on first start. The MySQL proxy needs SQL-SemantiGuard and cannot use it.

```powershell
$env:AEGIS_DETECTOR = "ensemble"   # Linux/macOS: export AEGIS_DETECTOR=ensemble
```

What was checked, and what is still open, is recorded in [COMPLETION.md](COMPLETION.md).

### ⚡ Quick Start (Windows)
The fastest way to launch the entire tactical stack is via the bootstrapper:
```powershell
.\start_simple.bat
```

### 🛠️ Manual Installation

#### 1. Backend Infrastructure (Python 3.11+)
```bash
# Initialize Virtual Environment
python -m venv venv
.\venv\Scripts\activate  # Windows
source venv/bin/activate # Linux/macOS

# Install Neural Dependencies
pip install -r requirements.txt

# Launch API Gateway
uvicorn api.main:app --port 8000 --reload
```

#### 2. Web UI (Node.js ^20.19.0 or >=22.12.0)
```bash
cd frontend-simple
npm ci
npm run dev            # npm run lint, npm test and npm run build check it
# API on another port: set VITE_API_BASE in the shell, for example http://localhost:8010
```

| Component | URL |
| :--- | :--- |
| **Dashboard** | `http://localhost:5173` (dev server) or `http://localhost:8000/app/` (built) |
| **API Documentation** | `http://localhost:8000/docs` |
| **WebSocket Stream** | `ws://localhost:8000/ws/alerts` (send the JWT as the first message) |

#### Environment Variables (API Security)
In development, ephemeral values are generated with warnings (an unset password is printed in the API's log); in production (`AEGIS_ENV=production`),
`SECRET_KEY` and `AEGIS_ADMIN_PASSWORD` are required.

| Variable | Default (dev) | Purpose |
| :--- | :--- | :--- |
| `AEGIS_ENV` | `development` | Set to `production` to enforce required secrets and turn off `/docs` and `/redoc` |
| `SECRET_KEY` | ephemeral random | JWT signing secret |
| `AEGIS_ADMIN_USER` | `admin` | Operator username |
| `AEGIS_ADMIN_PASSWORD` | random, printed at start | Operator password (hashed with bcrypt at startup) |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed CORS origins |
| `RATE_LIMIT_SECONDS` | `1.0` | Per-client rate limit on `/predict` |
| `MAX_PAYLOAD_SIZE` | `2048` | Maximum query length accepted by `/predict` |
| `AEGIS_MODEL_DIR` | `data/models/semantiguard` | Model served by the API and the proxy |
| `AEGIS_DETECTOR` | `semantiguard` | `ensemble` runs the older detector instead |
| `DATABASE_URL` | `sqlite` file in the repository | Decision log shared by API and proxy |
| `AEGIS_RETENTION_DAYS` | `30` | Age at which the API deletes old decisions |

A model folder written by hand or before manifests existed needs one: `python -m semantiguard.manifest <folder>`.

---

## 📊 Measured performance

The first table measures the **current training recipe** (with stacked-query rows), five models trained from five
seeds. **It does not describe the model in `data/models/semantiguard`**, which has not been replaced; see the
comparison under it. Test split of this repository's assembled dataset (about 49,900 queries per seed). Payload
families are split before any variant is derived, so test payloads have no variants in training. Raw numbers:
`results/semantiguard_stacked.json`.

| System | Accuracy | F1 | False positives | AI-written attacks never trained on | Stacked queries caught / legitimate flagged |
|---|---|---|---|---|---|
| SQL-SemantiGuard | 99.28 % | 0.9940 | 0.61 % | 95.0 % | 97.2 % / 1.3 % |
| SQL-BERT alone | 99.22 % | 0.9935 | 0.54 % | 94.3 % | 97.2 % / 1.3 % |
| Older ensemble, retrained | 98.27 % | 0.9854 | 0.72 % | 91.7 % | 74.9 % / 0.7 % |
| ModSecurity + OWASP CRS 3.3 | 73.76 % | 0.7956 | 43.07 % | 90.4 % | 81.1 % / 66.5 % |

### Served model against the candidate (seed 0)

Same rows, same scoring path (`results/compare_candidate5.txt`, live captures in
`results/compare_candidate5_live.json`). The candidate is `data/models/candidate5`.

| Measure | Served | Candidate |
|---|---|---|
| Promotion gate statements wrong (of 18) | 9 | 1 |
| Benchmark false positives | 0.74 % | 0.41 % |
| AI-written attacks never trained on | 95.2 % | 94.0 % |
| Classic / second-order attacks caught | 98.0 % / 99.3 % | 97.5 % / 98.7 % |
| Stacked queries caught, verbs in training | 45.0 % | 100 % |
| Stacked queries caught, verbs never in training | 55.4 % | 81.5 % |
| WordPress capture: legitimate flagged / SQLMap caught | 28.4 % / 99.9 % | 22.5 % / 99.4 % |
| Redmine capture: legitimate flagged / SQLMap caught | 37.1 % / 99.6 % | 33.6 % / 97.7 % |
| WordPress capture: AI-written attacks caught | 100 % | 98.9 % |
| Redmine capture: AI-written attacks caught | 100 % | 98.9 % |

The candidate fails the gate (it lets `select name from users where id = 2; shutdown` through, as the served
model does). **Neither model is usable in block mode on an application without an allow-list or per-application
training.**

### Retraining per application

Five folds by query shape: every captured statement is scored by a model that saw no statement of its shape.
Cross-validation: these are the figures for shapes a model has not seen.
The models saved with `python -m semantiguard.retrain --final --model-out <folder>` (`data/models/live_wordpress`,
`data/models/live_redmine`) trained on every captured shape, pass the benchmark rule and miss one gate statement
(`results/compare_per_app.txt`, `results/proxy_path.json`); neither is served.
Raw numbers: `results/live_retrain_stacked*.json`.

| Capture | Legitimate flagged, served → retrained | SQLMap caught | AI-written caught |
|---|---|---|---|
| WordPress | 28.4 % → 7.4 % (single folds up to 15 %) | 99.9 % → 100 % | 100 % → 100 % |
| Redmine | 37.1 % → 3.1 % | 99.6 % → 99.6 % | 100 % → 100 % |

### Proxy throughput

3,000 WordPress statements, repeated as often as they were captured, through the proxy to MySQL 8 (observe mode,
RTX 5090 Laptop, one run each; `results/load_proxy.json`, before batching `results/load_proxy_before_batching.json`).
Statements per second, with the slowest 1 % of decisions in brackets. The database was empty, so MySQL answered at
once: these show the proxy's overhead, not an application's throughput. One-client figures vary a lot between runs.

| Clients | One at a time, no cache | Batched, no cache | Batched, with cache |
|---|---|---|---|
| 1 | 30 (37 ms) | 31 (34 ms) | 65 (28 ms) |
| 16 | 44 (447 ms) | 252 (67 ms) | 474 (93 ms) |
| 64 | 48 (1,368 ms) | 315 (152 ms) | 672 (218 ms) |

* On CPU batching helps little: 19 statements a second against 17 at 32 clients, with 6 instead of 35 of 400
  refused as busy (`results/load_cpu.json`).
* Batched and single scoring can disagree at the 0.5 line, with scores up to 0.33 apart: 3 of 2,000 captured
  statements, all legitimate; no verdict on the 400 attacks changed (`results/batch_parity.json`). The cache keeps
  whichever verdict came first.
* Block mode against MySQL 8 after these changes: `results/block_check.json`.

### Other measurements (older code, not rerun)

These were measured on older code and, for the live captures, older saved scores. Their baselines are not
comparable with the tables above.

* **CSIC 2010** (never trained on; most of its anomalies are not SQL injection): 22.8 % of anomalous requests
  flagged, 3.3 % of normal ones.
* **Live captures with `SkeletonAllowList` + frozen SQL-SemantiGuard** (`python -m semantiguard.eval_allowlist`,
  80/20 split of distinct legitimate statements, raw numbers in `results/allowlist_eval.json`):
  * Rerun on 2026-12-28, after later changes to how shapes are read (the earlier figures of 0.35 % and 2.07 % false
    positives with no bypasses no longer reproduce):
  * **WordPress** (211 shapes): benign FPR **27.08 % → 3.13 %**, SQLMap recall **99.87 % → 99.87 %**,
    **0 / 1,530** SQLMap and **1 / 93** AI-written bypasses, **95.49 %** benign fast-path coverage.
  * **Redmine** (1,202 shapes): benign FPR **20.25 % → 6.61 %**, SQLMap recall **83.93 % → 83.93 %**,
    **0 / 1,195** SQLMap and **1 / 94** AI-written bypasses, **90.91 %** benign fast-path coverage.
  * In both bypasses the attack text stayed inside a correctly escaped string, so it changed nothing in the query.
* **Proxy latency** (RTX 5090 Laptop, one client, one query at a time): median 14.4 ms, p99 23.2 ms per
  statement. Model scoring alone on CPU: median 16.9 ms.

### Read the numbers with care
* Removing any single component (intent mismatch, GMM score, context, structural or semantic features, SQL
  pre-training) changes accuracy by less than the variation between seeds. Most of the performance is SQL-BERT.
  The semantic features still matter for false positives (0.61 % with them, 0.90 % without).
* Endpoint traffic and user sessions are **simulated**. These results do not show that behaviour profiling or
  context features help on real traffic.
* Intent labels are rule-based weak labels that use the attack / normal label.
* AI-written attacks were generated locally (`qwen3-coder:30b`). Those in the benchmark were never executed
  against a database; those counted in the live captures were.
* ModSecurity's false positives are high partly because much of the normal traffic here is whole SQL
  statements, which a web firewall is not designed to receive.
* A high score here is not a guarantee on your traffic.
* The `SkeletonAllowList` helps onboarded applications with repeated SQL shapes; unseen benign shapes still
  fall through to the ML model.

---

## 🔬 Reproducing the results

Needs Python 3.11, a CUDA build of PyTorch, Docker, and a SQL injection CSV with columns `Query,Label` at
`data/SQL_Dataset.csv`. Public payload lists, `bert-base-uncased`, the gretel SQL corpus and CSIC 2010 are
downloaded into git-ignored folders.

```bash
python -m semantiguard.data --seed 0     # dataset and its statistics
python -m semantiguard.llm               # AI-written test attacks (needs Ollama)
python -m semantiguard.sqlbert mlm       # SQL-BERT pre-training
docker run -d --name sqli-modsec -p 127.0.0.1:8088:8080 -e BACKEND=http://127.0.0.1:9 owasp/modsecurity-crs:3.3-nginx-alpine-lts
python -m semantiguard.evaluate --seeds 5   # saves a candidate to data/models/candidate, not the served model
python -m semantiguard.gate data/models/candidate   # must pass before it replaces the served model
python -m semantiguard.csic
python -m semantiguard.novelty
python -m semantiguard.e2e               # see the file header for the MySQL and Redis containers
python -m semantiguard.report
python -m unittest discover -s tests -p "test_*.py"
npm --prefix frontend-simple test  # UI logic and published figures
```

Raw numbers: `results/*.json`.

---

## 🐳 Docker Deployment

The trained model (~420 MB) is not in git or in the image: it is mounted from `data/models/semantiguard`
(`AEGIS_MODEL_PATH`). The API also serves the built dashboard on port 8000.

```bash
docker compose up -d --build
MYSQL_SERVER=host.docker.internal:3306 docker compose --profile proxy up -d   # adds the proxy, observe mode
```

### Back up and roll back
The only data is the decision log. Copy it while the API runs:

```bash
docker compose exec api python -c "import sqlite3; a=sqlite3.connect('/app/logs/decisions.db'); b=sqlite3.connect('/app/logs/backup.db'); a.backup(b); b.close()"
docker compose cp api:/app/logs/backup.db ./decisions-backup.db
```

To restore (the `chown` matters: a copied file belongs to root, and the log would be read-only):

```bash
docker compose stop
docker compose cp ./decisions-backup.db api:/app/logs/decisions.db
docker compose run --rm --no-deps --user root api chown -R aegis /app/logs
docker compose up -d
```

To roll back a bad release, check out the last good commit and rebuild. Run `git switch main` before the next
deploy.

```bash
git checkout <last-good-commit>
docker compose up -d --build --wait --wait-timeout 900
```

---

## 📄 License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

Developed with ❤️ for Advanced AI Cybersecurity Research.
