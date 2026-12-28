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

## Finished means, now

| # | Result |
|---|---|
| F1 | Partly: works with the private model, or with the weaker `ensemble` (checked in Docker) |
| F2 | **Fail**: block mode still refuses some ordinary statements |
| F3 | Pass |
| F4 | Pass |
| F5 | Pass for the pages checked; the licences of the template, fonts, images and GSAP are **not** confirmed |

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

Not checked: strict mode with a real allow-list, prepared statements, Redis sessions, concurrent clients, rollback,
deploy, Firefox and Safari, an accessibility scan, and the training scripts.

## Rechecked after the fixes

Rows not listed were not rerun; their status is the audit's.

| ID | Result after fix | Last checked (commit) |
|---|---|---|
| A2 | Pass: 422 for invalid Unicode, verdict with a locked database (live API) | d15e748 |
| P1 | Pass on the 13 probes: 12 refused, 1 was invalid SQL (MySQL 8) | 5b1b48a |
| P2 | **Fail**: 5 of 24 ordinary statements refused in block mode | 5b1b48a |
| P6, P9 | Pass (MySQL 8) | 5b1b48a |
| D3 | Pass: opens by id; a missing id says so (Chromium) | d15e748 |
| S1, S3, S4, S5 | Pass on the checks that failed; 24 GSAP warnings remain on the site | d15e748 |
| R2 | Partly: `ensemble` starts without the model (Docker); the default detector does not | d15e748 |
| R5 | Pass | 09d04f2 |
| R7 | Pass: image builds, runs as `aegis`; backup and restore rehearsed with Compose | bf9aae8 |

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
