# Completion record

## Final report (2026-12-28, code at `bdd71b8`)

**Verdict: not ready** to block traffic for a real application, or to publish the site as it stands. Observe mode,
the API and the console work on everything checked. Nothing has been pushed or deployed.

**Ledger, 73 rows:** Pass 60, Fail 3, Blocked 1, Not checked 9. At the audit: Pass 37, Fail 11, Not checked 25.

| Finished means (assumed) | Before | After |
|---|---|---|
| F1 Install and start from the README | Fail | **Partly**: the default model is private; `ensemble` works |
| F2 Block mode without breaking the application | Fail | **Fail**: 5 of 24 ordinary statements refused |
| F3 Observe mode and review | Pass | Pass |
| F4 Sign in, review, mark false positives | Partial | Pass |
| F5 Public pages leak nothing | Fail | Pass for data; the **content** has open issues (below) |

### The 30 areas

| # | Area | Now | # | Area | Now |
|---|---|---|---|---|---|
| 1 | Features | Fail (F1, F2) | 16 | Load | Pass (500 API calls, 30 proxy clients) |
| 2 | Screen states | Pass | 17 | Code quality | Pass (ruff not rerun) |
| 3 | Forms | Pass | 18 | Tests | Pass |
| 4 | API | Pass | 19 | Build and deploy | Fail (fresh clone); deploy not run |
| 5 | Login and permissions | Pass | 20 | Monitoring | Fail (no alerting) |
| 6 | Security | Fail (two advisories; token in localStorage) | 21 | Public pages | Fail (device pictures) |
| 7 | Privacy | Pass | 22 | Docs and legal | Fail (licences unconfirmed) |
| 8 | Database | Pass (backup, restore, rollback) | 23 | Reliability and cost | Not checked |
| 9 | External services | Pass | 24 | Mobile and desktop apps | N/A |
| 10 | Jobs, real time | Pass | 25 | ML and data | Not checked (no training run) |
| 11 | AI behaviour | Fail | 26 | Command line | Not checked in full |
| 12 | Responsive UI | Pass | 27 | Games | N/A |
| 13 | Accessibility | Pass on an automated scan; no screen reader | 28 | Hardware | N/A |
| 14 | Browsers | Not checked (Chromium only) | 29 | Research claims | Not checked in full |
| 15 | Performance | Not checked (no targets set) | 30 | Proxy specifics | Pass |

### Found in this last round
* The official MySQL Python driver **could not connect** in block mode. Fixed.
* Allow-list figures in the README and on `/benchmarks` no longer reproduced (3.1 % and 6.6 % false positives, not
  0.35 % and 2.07 %; one AI-written statement per application passes, harmlessly, inside a quoted string). Corrected.
* The simulator reported every verdict as an error on a redirected Windows console. Fixed.
* Accessibility: page language, unnamed links, footer contrast, unfocusable code. Fixed.
* The home page advertised a physical device that does not exist. **Copy rewritten** to describe the software
  (2026-12-28): labels, headings, search and social text, and the structured data, which also claimed a 5-star
  rating from one review and a pre-order.
* Both 3D device models are **replaced** by an inspection stack built in code (`inspectionStack.js`): six layers,
  one per label. The hero no longer plays a terminal clip that showed a wireless attack tool.
* **Still shows a device:** the handheld picture, the screen videos drawn over it and the social share image.

### Commands run
`python -m unittest discover -s tests -p "test_*.py"` (169 pass), `npm run lint`, `npm test` (17 pass), `npm audit`
(0), five guard mutations (all caught), `semantiguard.proxy` against MySQL 8 with PyMySQL, mysql-connector,
SQLAlchemy and the `mysql` client, `semantiguard.manifest|data|gate|csic|eval_allowlist|report|e2e`,
`waf/simulator.py`, `docker compose` build, backup, restore and rollback, axe-core on every page.

### Still blocked or unchecked
* `semantiguard.novelty` needs the scores file that `evaluate` writes.
* Not run: `llm`, `sqlbert mlm`, `evaluate`, `capture`, `redmine`, `retrain` (training), `start_simple.bat` (port
  8000 was in use), CI on the new commits (no Actions quota), deploy, Firefox, Safari, a screen reader.

### Your manual steps
1. Decide the open questions below. 2. Push `main` when you want it on GitHub. 3. Before deploying: add
`--mode block` only if you accept the refusals; `chown` an old log volume (see Upgrading).

### Release and rollback
Back up the log, pull, `docker compose up -d --build --wait`, check `/healthz`. To roll back, check out the last good
commit and rebuild; rehearsed from the new build to `0aa4368` and forward again with the log intact.

Audit of 2026-12-27 at `0aa4368`; fixes committed straight to `main` from 2026-12-28 (operator's instruction: no
pull request, no GitHub Actions, nothing pushed).

## Finished means at the audit (assumed, not yet confirmed)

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

| ID | Sev | Problem | Status now | Checked by |
|---|---|---|---|---|
| B1 | P0 | Home form posts to webflow.com | Fixed | Browser: no form, no outside requests on four pages |
| B2 | P0 | Fresh clone cannot start the default detector | **Open**: model stays private; README gives the `ensemble` route | Docker: `ensemble` starts without the model |
| B3 | P0 | Block mode refuses ordinary SQL | **Partly**: observe is the default; 5 of 24 ordinary statements still refused in block mode (was 8) | MySQL 8 probe |
| B4 | P1 | Tests pass with auth, blocking or limits removed | Fixed | 5 of 5 mutants now fail the suite |
| B5 | P1 | `LOAD_FILE` forwarded | Fixed: the words are refused anywhere in a statement, strings included | MySQL 8, unit tests |
| B6 | P1 | `/predict` 500 on a lone surrogate | Fixed (422) | Live API |
| B7 | P1 | `/predict` 500 when the database is locked | Fixed: verdict returned, `id` null | Live API with a locked database |
| B8 | P1 | Proxy silent when MySQL is down | Fixed | Stopped MySQL |
| B9 | P1 | Decisions older than 500 cannot be opened | Fixed: `GET /decision` | Browser; not tried with more than 500 rows |
| B10 | P1 | Ensemble crashes on a redirected Windows console | Fixed | Loaded with cp1252 output |
| B11 | P1 | Two effective dates | Fixed | Unit test |
| B12 | P1 | Smoke test checks no verdicts | Fixed: asserts 401, 413, 429 and five clear verdicts | Run against a local `ensemble`; not run in CI |
| B13 | P1 | No rollback or backup steps | Documented | Backup and restore rehearsed with Compose; rollback not run |
| B14 | P1 | Dependency advisories | **Partly**: torch 2.13.0, pip and setuptools updated; `lightgbm` and `pillow` have no fixed release | Identical scores on 1,018 statements; pip-audit |
| B15 | P2 | Dead links, 404 shows home page, GSAP warnings, unlabeled field | **Partly**: all fixed except 24 GSAP console warnings | Browser |
| B16 | P2 | No robots.txt | Fixed (no sitemap: domain unknown) | Live request |
| B17 | P2 | Root container; inline scripts; token in localStorage | **Partly**: non-root, no inline script under `/app/`; the site's inline scripts and the token's storage are unchanged | Docker, live headers |
| B18 | P2 | Tracked database; no `.env.example`; stale roadmap | Fixed: untracked (history keeps it), example added, roadmap marked historical | `git status` |

## Found while fixing

* An automated review found that the first `LOAD_FILE` rule could be got round with quoting tricks, and that the
  first session-statement pass allowed `SET NAMES gbk`. Both were fixed with tests.
* A failed database write copied the statement into the server log. Fixed.
* `frontend-simple/.env.local` (local, untracked) makes a local console build call port 8010. Docker ignores it.
* `index.html` of the console is sent without `Cache-Control`, so a browser can keep the old page after an upgrade.
  Not changed.

## Upgrading

* The proxy now observes unless started with `--mode block`. Add it wherever blocking is expected.
* `--strict` now requires `--mode block`.
* A decision-log volume made by an earlier image belongs to root:
  `docker compose run --rm --user root api chown -R aegis /app/logs`

## Open, for the operator

1. Push `main`? Nothing is pushed. A push runs GitHub Actions and may deploy a preview; pull request 9 will close as merged.
2. Where should the model be published, if anywhere?
3. Do you have the right to publish the template's scripts, fonts and images, and GSAP?
4. Is `discord.gg/WpUJerxwFh` your server?
5. Is anything deployed from this repository? A live copy of the old home page still has the form.
6. Should `/predict` keep storing text as typed?
7. Retrain per application to get block mode usable?
8. `.vercelignore` and `sentinel-aegis/vercel.json`: commit or delete?
9. No device exists (your answer). **Decided by you, 2026-12-29: leave the handheld picture, its videos and the share image as they are.** Still open: `Explode_model.glb` (38 MB) and `sentinel-hero.glb` are now unused: delete them? The handheld picture's screen reads "NEOCONDA v2.2.1" and "NeoAI", which looks like another product's branding: check you may use it.

## Ledger (73 rows)

Method: live HTTP requests (A), a throwaway MySQL 8 through the proxy (P), Chromium through Playwright (U, D, S, J),
local commands and CI results (R). Scripts (X) were not run.

| ID | Item | At audit | Now |
|---|---|---|---|
| A1 | `POST /token` | Pass | Pass |
| A2 | `POST /predict` | Fail (B6, B7) | Pass |
| A3 | `GET /logs` | Pass | Pass |
| A4 | `POST /logs/review` | Pass | Pass |
| A5 | `GET /endpoints` | Pass | Pass |
| A6 | `GET /healthz` | Pass | Pass |
| A7 | `WS /ws/alerts` | Pass | Pass |
| A8 | `/docs`, `/openapi.json` (development) | Pass | Pass |
| A9 | Static mounts and traversal | Pass | Pass |
| P1 | Attacks refused | Fail (B5) | Pass |
| P2 | Ordinary SQL forwarded | Fail (B3) | **Fail** |
| P3 | Observe mode | Pass | Pass |
| P4 | Model timeout, block | Pass | Pass |
| P5 | Model timeout, rules fallback | Pass | Pass |
| P6 | Multi-statement refused | Pass | Pass |
| P7 | TLS-preferring client connects | Pass | Pass |
| P8 | Literal redaction | Pass | Pass |
| P9 | MySQL down is logged | Fail (B8) | Pass |
| P10 | Strict mode with an allow-list | Not checked | Pass |
| P11 | Prepared statements | Not checked | Pass |
| P12 | Redis sessions | Not checked | Pass |
| P13 | Concurrent clients, mid-query drop, log database down | Not checked | Pass |
| U1 | `/app/` | Pass | Pass |
| U2 | Product | Pass | Pass |
| U3 | Demo scenarios | Not checked | Pass |
| U4 | Guides index | Pass | Pass |
| U5 | Quickstart | Pass | Pass |
| U6 | Operating modes | Pass | Pass |
| U7 | Decision log guide | Pass | Pass |
| U8 | Benchmarks | Pass | Pass |
| U9 | Status | Pass | Pass |
| U10 | Login | Pass | Pass |
| U11 | Not-found page | Pass | Pass |
| D1 | Overview | Pass | Pass |
| D2 | Decisions and live row | Pass | Pass |
| D3 | Decision detail | Fail (B9) | Pass |
| D4 | Check a statement | Pass | Pass |
| D5 | System | Pass | Pass |
| D6 | Unknown dashboard page | Not checked | Pass |
| D7 | Guest redirect and sign out | Pass | Pass |
| S1 | Home | Fail (B1, B15) | **Fail** (device pictures; 24 GSAP warnings) |
| S2 | API reference | Pass | Pass |
| S3 | Privacy | Fail (B1, B11) | Pass |
| S4 | Terms | Fail (B15) | Pass |
| S5 | Unknown address | Fail (B15) | Pass |
| J1 | Live decision stream | Pass | Pass |
| J2 | Retention purge | Pass | Pass |
| J3 | Proxy log writer | Pass | Pass |
| J4 | Proxy periodic report | Not checked | Pass |
| R1 | Clean install and unit tests | Pass | Pass |
| R2 | Start from a fresh clone | Fail (B2) | **Fail** (default detector) |
| R3 | UI install, lint, test, build, audit | Pass | Pass |
| R4 | CI on `0aa4368` | Pass | Not checked on new commits |
| R5 | Ensemble fallback | Fail (B10) | Pass |
| R6 | Deploy | Not checked | Not checked |
| R7 | Local Docker build | Not checked | Pass |
| R8 | Production start with a missing variable | Pass | Pass |
| X1, X2, X6, X7, X10, X11, X9, X15 | `manifest`, `data`, `gate`, `csic`, `report`, `eval_allowlist`, `e2e`, `waf/simulator.py` | Not checked | Pass (`gate` runs and reports the model 9 of 18 wrong) |
| X8 | `novelty` | Not checked | Blocked |
| X3, X4, X5, X12, X13, X14, X16 | `llm`, `sqlbert mlm`, `evaluate`, `capture`, `redmine`, `retrain`, `start_simple.bat` | Not checked | Not checked |

## Disclosure

One dummy address (`audit@example.test`) was submitted to the template's Webflow form during the audit. Whether it
arrived is unknown.
