# Verification report — 8 December 2026

Repository: `Varora-24/Smart-Fitness-Trainer`. Baseline: `3cc3fae`.
This report covers the audit remediation described in `AUDIT_REMEDIATION_2026-12-08.md`.
It supersedes historical verification claims for that remediation, without changing
the dated historical audit/testing reports.

## Observed local results

| Check | Actual result |
|---|---|
| Clean hash-locked Python 3.11.9 development environment; `pytest -q` | **270 passed, 2 skipped**, 10.26 seconds |
| Ruff across `core app main.py tests setup.py` | Passed |
| Mypy across `core app main.py --ignore-missing-imports` | Passed: 39 source files; source implementation used because host policy blocks the optional compiled Mypy DLL |
| `pip check` | No broken requirements |
| Runtime lock `pip-audit` | No known vulnerabilities; no advisory exclusions |
| Development lock `pip-audit` | No known vulnerabilities; no advisory exclusions |
| Optional ML lock `pip-audit` | No known vulnerabilities; no advisory exclusions |
| Bandit `-r core app -ll` | No medium/high findings |
| Official Gitleaks 8.30.1, checksum verified | No leaks in the source snapshot; output fully redacted |
| Actual PostgreSQL via PGlite | **39 assertions passed**: fresh/rerun migration, owned access, anonymous rejection, atomic retry/rollback, five upload permits, export/delete, legacy grants/verifier retirement, NULL symmetry |
| Built wheel installed into a separate target directory | Packaged model/license/pages/icons/images/CSS present; actual native MediaPipe inference and idempotent cleanup passed outside checkout |
| Actual uploaded-video production worker | Native MediaPipe yoga analysis and annotated output passed; timeout/cancel/stuck-child cleanup regressions passed |
| Actual OpenCV encode/decode | Source 60 FPS output timing passed |
| Streamlit Home AppTest | Login forms rendered without contacting a provider |
| Actual loopback Streamlit process | Health and root returned HTTP 200; process terminated cleanly after verification |
| `git diff --check` | Passed |

Runtime, dev, and ML audits inspect their separately locked graphs. The first
runtime advisory request encountered a cache/service JSON error; a repeat with a
writable workspace cache completed successfully. That transient failure was not
treated as a clean result.

## Regression scope

- Authentication: callback binding, replay/expiry, original-tab consumption,
  SDK construction, expired/wrong-owner sessions, logout while streaming.
- Persistence/privacy: authenticated owner filters, atomic RPC payloads,
  unconfirmed writes, stable retry IDs, aggregate/rep label consistency, personal
  export/deletion, reconnect retention, foreign snapshots not saved/downloaded.
- Tracking: mandatory posture/ROM/tempo/stability gates, rest/pause tempo bypasses,
  unilateral lunges, visibility-side changes, incomplete-rep reset, source frame
  rates, unavailable symmetry, optional ML abstention/gate precedence.
- Video/lifecycle: page result retention, valid versus observed yoga time, actual
  subprocess inference, malformed metadata, decoded/output limits, deadline,
  cancellation, writer/decoder/model failures, tempdir and native cleanup.
- Nutrition: declared adult/formula scope, nonfinite/unsupported inputs, feasible
  calorie budgets, nonnegative macros, energy consistency, truthful save failures.
- Packaging/deployment: native inference from an installed wheel, runtime resource
  paths, allowlisted Docker context, injected credentials and TURN configuration.

## Limits and deployment status

The two local skips require an opt-in LOCAL Supabase stack. Docker/Supabase CLI
are unavailable on this Windows host. Embedded PostgreSQL verifies actual SQL,
but its single in-memory session is not a full hosted Supabase service or a
concurrent HTTP load test. CI supplies fresh-stack pgTAP and concurrent two-user
HTTP verification plus Linux Python 3.11/3.12 and Docker checks.

Hosted schema migration is a separate external action requiring an authenticated
administrator. A Git push does not apply SQL to the configured Supabase project.
Inspect `supabase/preflight.sql`, existing schema/data, and backups first. Actual
hosted application/verification status must be reported separately.

Windows Application Control blocks some native components in this environment,
including WebRTC transport and optional ML fitting. Core/native pose/video tests
pass; this is not a verified real browser camera/Google/TURN session. Camera and
provider acceptance, mobile networks, distributed capacity, backup recovery, and
independent biomechanical/clinical validation remain deployment/data work.

Post-push test and hosted Actions outcomes will be recorded after the release
commit is available; no hosted pass is claimed by this preliminary local report.
