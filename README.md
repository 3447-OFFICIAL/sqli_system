# 🛡️ Aegis Sentinel: AI-Powered SQLi Detection System

[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/UI-React%2019-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Build-Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![Tailwind](https://img.shields.io/badge/CSS-Tailwind%20v4-38B2AC?style=for-the-badge&logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![ML](https://img.shields.io/badge/ML-Ensemble%20AI-FF6F00?style=for-the-badge&logo=tensorflow&logoColor=white)](https://www.tensorflow.org/)

**Aegis Sentinel** is a research project on detecting SQL injection from the structure and intent of a query rather than from signatures alone.

---

## 🏛️ System Architecture

Two detectors live in this repository. The API uses **SQL-SemantiGuard** when a trained model exists in
`data/models/semantiguard`, and otherwise the older ensemble.

### SQL-SemantiGuard (`semantiguard/`)
1. Normalisation (URL / double-URL decoding, Unicode NFKC, comment and null-byte removal).
2. 19 structural features from the `sqlparse` token stream.
3. SQL-BERT: `bert-base-uncased` with 847 added tokens, masked-language-model pre-training on 239,343 SQL
   statements, then 23 intent classes with a 128-d projection.
4. Per-endpoint Gaussian mixture profiles and Jensen-Shannon intent mismatch.
5. 12 session / HTTP context features.
6. LightGBM on the 160 features, blended 0.45 / 0.55 with SQL-BERT.

It also runs as an inline MySQL proxy (`python -m semantiguard.proxy [--allowlist allowlist.json]`).
An optional AMNESIA-style query-skeleton allow-list (`semantiguard/skeleton.py`) can sit in front of the
detector for onboarded apps; it rejects high-risk patterns, comments, null bytes, and unbalanced quotes before
matching or learning a shape.

`sqlbert.encode()` uses overlapping sliding windows for statements longer than 128 tokens (keeping the most
adversarial chunk) so attackers cannot hide payloads past the truncation limit. `Detector.explain()` runs a
single encoder pass per request.

### Older ensemble (`model/`)
A rule filter followed by six scikit-learn / boosting classifiers and a character LSTM.

---

## 🎨 Operational Dashboard

The web UI opens on a landing page at `/`; the dashboard is at `/#console`.

The **Aegis Deep Dark 2.0** interface provides real-time situational awareness:
*   **📊 Traffic Sandbox**: Test payloads against the Sentinel engine with immediate feedback.
*   **📡 Live WebSocket Stream**: Real-time intercept logs visualized with threat probability gauges.
*   **🕸️ Radar Consensus**: Visualize how different model tiers (Semantic, Boolean, Time, etc.) perceive the threat.
*   **📜 Forensic Audit Ledger**: A comprehensive history of intercepted queries with full metadata storage.

---

## 🚀 Getting Started

### ⚡ Quick Start (Windows)
The fastest way to launch the entire tactical stack is via the bootstrapper:
```powershell
.\start_simple.bat
```

### 🛠️ Manual Installation

#### 1. Backend Infrastructure (Python 3.10+)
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

#### 2. Frontend Command Center (Node.js 18+)
```bash
cd frontend-simple
npm install
npm run dev
```

| Component | URL |
| :--- | :--- |
| **Dashboard** | `http://localhost:5173` |
| **API Documentation** | `http://localhost:8000/docs` |
| **WebSocket Stream** | `ws://localhost:8000/ws/alerts?token=<jwt>` |

#### Environment Variables (API Security)
In development, ephemeral defaults are generated with warnings; in production (`AEGIS_ENV=production`),
`SECRET_KEY` and `AEGIS_ADMIN_PASSWORD` are required.

| Variable | Default (dev) | Purpose |
| :--- | :--- | :--- |
| `AEGIS_ENV` | `development` | Set to `production` to enforce required secrets |
| `SECRET_KEY` | ephemeral random | JWT signing secret |
| `AEGIS_ADMIN_USER` | `admin` | Operator username |
| `AEGIS_ADMIN_PASSWORD` | `admin123` | Operator password (hashed with bcrypt at startup) |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed CORS origins |
| `RATE_LIMIT_SECONDS` | `1.0` | Per-client rate limit on `/predict` |
| `MAX_PAYLOAD_SIZE` | `2048` | Maximum query length accepted by `/predict` |

---

## 📊 Measured performance

Test split of this repository's assembled dataset (about 47,500 queries per seed), mean of 5 seeds. Payload
families are split before any variant is derived, so test payloads have no variants in training.

| System | Accuracy | F1 | False positives | AI-written attacks never trained on |
|---|---|---|---|---|
| SQL-SemantiGuard | 99.21 % | 0.9934 | 0.62 % | 95.2 % |
| SQL-BERT alone | 99.13 % | 0.9927 | 0.60 % | 94.0 % |
| Older ensemble, retrained | 98.37 % | 0.9863 | 0.58 % | 83.2 % |
| ModSecurity + OWASP CRS 3.3 | 73.76 % | 0.7953 | 42.76 % | 90.4 % |

* **CSIC 2010** (never trained on; most of its anomalies are not SQL injection): 22.8 % of anomalous requests
  flagged, 3.3 % of normal ones.
> The allow-list has since become stricter, and the figures below predate that. Re-run on the same captures:
> legitimate statements allow-listed are 95.5% for WordPress (was 99.3%) and 90.9% for Redmine (was 95.9%);
> false positives are 3.1% (was 0.3%) and 6.6% (was 2.1%). Much of this comes from refusing quoted text whose
> end depends on the server's backslash handling. Lists saved with `save()` before this need learning again.

* **Live captures with `SkeletonAllowList` + frozen SQL-SemantiGuard** (`python -m semantiguard.eval_allowlist`,
  80/20 split of distinct legitimate statements, raw numbers in `results/allowlist_eval.json`):
  * **WordPress** (203 shapes): benign FPR **27.08 % → 0.35 %**, SQLMap recall **99.87 % → 99.87 %**,
    **0 / 1,530** SQLMap and **0 / 93** AI-written bypasses, **99.31 %** benign fast-path coverage.
  * **Redmine** (957 shapes): benign FPR **20.25 % → 2.07 %**, SQLMap recall **83.93 % → 83.93 %**,
    **0 / 1,195** SQLMap and **0 / 94** AI-written bypasses, **95.87 %** benign fast-path coverage.
* **Proxy latency** (RTX 5090 Laptop, one client, one query at a time): median 14.4 ms, p99 23.2 ms per
  statement. Model scoring alone on CPU: median 16.9 ms.

### Read the numbers with care
* Removing any single component (intent mismatch, GMM score, context, structural features, SQL pre-training)
  changes accuracy by less than the variation between seeds. Most of the performance is SQL-BERT.
* Endpoint traffic and user sessions are **simulated**. These results do not show that behaviour profiling or
  context features help on real traffic.
* Intent labels are rule-based weak labels that use the attack / normal label.
* AI-written attacks were generated locally (`qwen3-coder:30b`) and never executed against a database.
* ModSecurity's false positives are high partly because much of the normal traffic here is whole SQL
  statements, which a web firewall is not designed to receive.
* SQL-BERT reads the first 128 tokens of a statement.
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
python -m semantiguard.evaluate --seeds 5
python -m semantiguard.csic
python -m semantiguard.novelty
python -m semantiguard.e2e               # see the file header for the MySQL and Redis containers
python -m semantiguard.report
python -m unittest tests.test_defects tests.test_data tests.test_ast tests.test_intent tests.test_behaviour tests.test_proxy
```

Raw numbers: `results/*.json`.

---

## 🐳 Docker Deployment

```bash
docker build -t aegis-sentinel .
docker run -p 8000:8000 aegis-sentinel
```

---

## 📄 License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

Developed with ❤️ for Advanced AI Cybersecurity Research.
