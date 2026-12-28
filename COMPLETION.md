# Completion record

Audit of 2026-12-27 at `0aa4368`; fixes committed straight to `main` from 2026-12-28 (operator's instruction: no
pull request, no GitHub Actions, nothing pushed).

## Finished means (assumed, not yet confirmed)

| # | A user can | At audit |
|---|---|---|
| F1 | Install and start it from the README | Fail |
| F2 | Put the proxy in block mode without breaking the application | Fail |
| F3 | Run observe mode and see proxy decisions | Pass |
| F4 | Sign in, review decisions, mark false positives | Partial |
| F5 | Read the public pages with nothing leaking to third parties | Fail |

## Decisions used (recommended answers)

1. Remove the home page form. 2. Do not publish the model; document that it is private. 3. Proxy defaults to observe.
4. Site treated as not live; `.vercelignore` and `vercel.json` stay untracked. 5. Template and GSAP licensing: nothing
changed, Blocked. 6. `/predict` keeps storing text as typed: unchanged.

## Problems

| ID | Sev | Problem | Status |
|---|---|---|---|
| B1 | P0 | Home form posts to webflow.com | Open |
| B2 | P0 | Fresh clone cannot start the default detector | Open |
| B3 | P0 | Block mode refuses ordinary SQL | Open |
| B4 | P1 | Tests pass with auth, blocking or limits removed | Open |
| B5 | P1 | `LOAD_FILE` forwarded | Open |
| B6 | P1 | `/predict` 500 on a lone surrogate | Open |
| B7 | P1 | `/predict` 500 when the database is locked | Open |
| B8 | P1 | Proxy silent when MySQL is down | Open |
| B9 | P1 | Decisions older than 500 cannot be opened | Open |
| B10 | P1 | Ensemble crashes when output is redirected on Windows | Open |
| B11 | P1 | Privacy page shows two effective dates | Open |
| B12 | P1 | CI smoke test checks no verdicts | Open |
| B13 | P1 | No rollback or backup steps | Open |
| B14 | P1 | Dependency advisories | Open |
| B15 | P2 | Dead links, 404 shows home page, GSAP warnings, unlabeled field | Open |
| B16 | P2 | No robots.txt | Open |
| B17 | P2 | Container runs as root; inline scripts allowed; token in localStorage | Open |
| B18 | P2 | `sqli_logs.db` tracked; no `.env.example`; stale roadmap | Open |

## Ledger at audit (73 rows: Pass 37, Fail 11, Not checked 25)

Method: live HTTP requests (A), a throwaway MySQL 8 through the proxy (P), Chromium through Playwright (U, D, S, J),
local commands and CI results (R). Scripts (X) were not run.

| ID | Item | Status at audit |
|---|---|---|
| A1 | `POST /token` | Pass |
| A2 | `POST /predict` | Fail (B6, B7) |
| A3 | `GET /logs` | Pass |
| A4 | `POST /logs/review` | Pass |
| A5 | `GET /endpoints` | Pass |
| A6 | `GET /healthz` | Pass |
| A7 | `WS /ws/alerts` | Pass |
| A8 | `/docs`, `/openapi.json` (development) | Pass |
| A9 | Static mounts and traversal | Pass |
| P1 | Attacks refused | Fail (B5) |
| P2 | Ordinary SQL forwarded | Fail (B3) |
| P3 | Observe mode | Pass |
| P4 | Model timeout, block | Pass |
| P5 | Model timeout, rules fallback | Pass |
| P6 | Multi-statement refused | Pass |
| P7 | TLS-preferring client connects | Pass |
| P8 | Literal redaction | Pass |
| P9 | MySQL down is logged | Fail (B8) |
| P10 | Strict mode with an allow-list | Not checked |
| P11 | Prepared statements | Not checked |
| P12 | Redis sessions | Not checked |
| P13 | Concurrent clients, mid-query drop, log database down | Not checked |
| U1 | `/app/` | Pass |
| U2 | Product | Pass |
| U3 | Demo scenarios | Not checked |
| U4 | Guides index | Pass |
| U5 | Quickstart | Pass |
| U6 | Operating modes | Pass |
| U7 | Decision log guide | Pass |
| U8 | Benchmarks | Pass |
| U9 | Status | Pass |
| U10 | Login | Pass |
| U11 | Not-found page | Pass |
| D1 | Overview | Pass |
| D2 | Decisions and live row | Pass |
| D3 | Decision detail | Fail (B9) |
| D4 | Check a statement | Pass |
| D5 | System | Pass |
| D6 | Unknown dashboard page | Not checked |
| D7 | Guest redirect and sign out | Pass |
| S1 | Home | Fail (B1, B15) |
| S2 | API reference | Pass |
| S3 | Privacy | Fail (B1, B11) |
| S4 | Terms | Fail (B15) |
| S5 | Unknown address | Fail (B15) |
| J1 | Live decision stream | Pass |
| J2 | Retention purge | Pass |
| J3 | Proxy log writer | Pass |
| J4 | Proxy periodic report | Not checked |
| R1 | Clean install and unit tests | Pass |
| R2 | Start from a fresh clone | Fail (B2) |
| R3 | UI install, lint, test, build, audit | Pass |
| R4 | CI on `0aa4368` | Pass |
| R5 | Ensemble fallback | Fail (B10) |
| R6 | Deploy | Not checked |
| R7 | Local Docker build | Not checked |
| R8 | Production start with a missing variable | Pass |
| X1–X16 | `manifest`, `data`, `llm`, `sqlbert mlm`, `evaluate`, `gate`, `csic`, `novelty`, `e2e`, `report`, `eval_allowlist`, `capture`, `redmine`, `retrain`, `waf/simulator.py`, `start_simple.bat` | Not checked |

## Disclosure

One dummy address (`audit@example.test`) was submitted to the template's Webflow form during the audit. Whether it
arrived is unknown.
