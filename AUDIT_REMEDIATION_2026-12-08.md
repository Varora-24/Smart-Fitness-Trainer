# Audit remediation — 8 December 2026

Repository: [Varora-24/Smart-Fitness-Trainer](https://github.com/Varora-24/Smart-Fitness-Trainer).
Baseline: `3cc3faeb9e93db6638aba407b3db3a92973a000c`.
This record maps the findings in `PROJECT_AUDIT_2026-12-05.md` to the implementation.
The original report is a historical assessment of that baseline.

## Finding-by-finding changes

| Finding | Repository remediation | Main regression evidence |
|---|---|---|
| F01: shared latest-workout privacy | History uses the authenticated owner's records. No web reader or desktop writer uses shared `last_session.json`. Private export/delete flows are provided. | `test_db_security.py`, `test_auth.py`, `test_analysis_pages.py` |
| F02: unbound OAuth callback | Expiring, bounded PKCE transaction registry; original tab retains a separate consume secret. Callback tab cannot adopt a login. Legacy verifier links are rejected and database access revoked. | `test_auth.py` including real SDK construction and cross-browser/replay/expiry cases |
| F03: invalid posture labelled clean | Required posture chains, confidence, and mandatory quality gates cap the final score and determine the authoritative label. | `test_rep_quality_gates.py`, `test_frame_pipeline.py` |
| F04: rest bypasses tempo | Rep initiation follows movement onset; stationary time cannot substitute for observed movement in quality decisions. | `test_rep_quality_gates.py`, `test_exercises.py` |
| F05: unauthenticated inference-thread writes | Processors collect immutable snapshots; authenticated Streamlit script code performs persistence. | `test_live_processors.py`, `test_live_ui.py`, `test_db_security.py` |
| F06: yoga upload crash | UI-independent typed analysis results distinguish repetitions from holds and retain yoga results/downloads across reruns. | `test_video_analysis.py`, `test_analysis_pages.py` |
| F07: vulnerable/incompatible dependencies | Updated runtime graph, compatible NumPy/Arrow/MediaPipe versions, separate hash-locked runtime/dev/ML inputs, clean installation verification. | Unsuppressed `pip-audit`, `pip check`, native video/model smoke cases |
| F08: camera workers/models retained | One WebRTC-owned processing queue, newest frame only, synchronized idempotent finalization/cleanup, bounded concurrent streams, logout cleanup. Reconnect retains unsaved owned workouts. | `test_live_processors.py`, `test_live_ui.py`, `test_auth.py` |
| F09: default-squat video warnings | Batch geometry classifier evaluates confident samples instead of voting its initial state. | `test_exercise_classifier.py`, `test_video_analysis.py` |
| F10: wrong session exercise attribution | One stable workout UUID spans exercise switches; each rep records its own exercise and mixed summaries remain explicit. | `test_session_tracker.py`, `test_frame_pipeline.py`, `test_live_processors.py` |
| F11: end/export lifecycle | Explicit end freezes duration/counts; database UUID retries and optional CSV exports are idempotent. | `test_session_tracker.py`, `test_live_processors.py`, `test_db_security.py` |
| F12: yoga mean hides failed joint | Every essential joint check must pass, with required confidence. | `test_yoga_tracker.py`, `test_surya_namaskar.py` |
| F13: absent joints treated as measured | Required landmark chains invalidate uncertain frames; gaps/occlusions reset incomplete reps. Unavailable symmetry is explicitly represented. | `test_exercises.py`, `test_rep_quality_gates.py`, `test_frame_pipeline.py` |
| F14: bilateral lunge assumptions | Active/front-leg selection and lunge-specific alignment replace inappropriate bilateral symmetry decisions. | `test_exercises.py`, `test_rep_quality_gates.py` |
| F15: ML contradicts gates | Opt-in, lazily imported ML cannot override mandatory failures; final labels, scores, counters, and exports agree. Training rejects circular rule/model labels and separates participant holdout. | `test_frame_pipeline.py`, `test_ml_training.py` |
| F16: processing/FPS-dependent metrics | Media timestamps drive recorded analysis; time-based smoothing/control and real output FPS remove processing-speed dependence. | `test_video_analysis.py`, `test_exercises.py`, `test_webcam_retry.py` |
| F17: misleading held duration | Detected time, valid time, longest valid hold, and completion are distinct. Timed Surya fallback is disclosed as guidance. | `test_video_analysis.py`, `test_live_processors.py`, `test_analysis_pages.py` |
| F18: infeasible nutrition | Explicit adult/formula scope, finite/range checks, feasible energy budgets, nonnegative macros, consistent macro energy, truthful save errors. | `test_nutrition.py`, `test_analysis_pages.py` |
| F19: racy upload quotas | Owner-bound SQL RPC serializes reservations with transaction advisory locks; callers cannot choose the limit/owner or directly alter quota rows. | `test_upload_limits.py`, SQL pgTAP, opt-in concurrent local HTTP tests |
| F20: unbounded decoded work | Actual decoded frame/time/resolution/output limits, per-process admission, standalone child processes, parent deadline/cancellation with terminate/kill/wait. | `test_video_analysis.py` including stuck-child and actual production worker cases |
| F21: silent partial persistence | Atomic aggregate+rep RPC validates payloads and raises failures; stable retry IDs prevent duplicates. Save/retry/download UI reports actual state. | `test_db_security.py`, `test_analysis_pages.py`, `test_live_ui.py`, PostgreSQL rollback assertions |
| F22: stale yoga/live display | Streamlit fragments refresh synchronized metrics, completion, voice, and finalization on the script thread. | `test_live_processors.py`, page regressions; real browser acceptance remains required |
| F23: native resource error cleanup | Deterministic capture/writer/model cleanup, desktop nested `finally`, worker termination before tempdir removal. | `test_video_analysis.py`, `test_pose_module.py`, `test_webcam_retry.py`, `test_live_processors.py` |
| F24: unsafe container build context | Allowlisted context/source copies; credentials injected at runtime; nonroot, read-only Compose service with temporary storage and health check. | CI container build/health/content assertions; local Docker unavailable |
| F25: indefinite vulnerability exclusions | Security workflow audits the complete locked runtime graph without advisory exclusions and retains JSON output. | Runtime/dev/ML audits; CI security scan |

## Additional corrections

- Shoulder-press extension ROM follows its actual completion direction.
- Google SDK options use the installed synchronous SDK type and are tested without a network call.
- Migration revokes inherited `PUBLIC` table privileges, including RLS-bypassing `TRUNCATE`, and all legacy OAuth verifier overloads.
- Camera snapshots and reconnect recovery enforce ownership before rendering, downloading, or saving.
- Browser speech inserts JSON-encoded content. Desktop speech waits with a timeout.
- Deployment supports TURN credentials; setup documents routing, privacy, retention, and capacity limits.
- Packaged distribution resources and deployment configuration are verified separately from checkout imports.

## Deployment status and remaining validation

The migration is versioned at `supabase/migrations/202612070001_secure_workout_persistence.sql`.
`supabase/preflight.sql` provides a read-only schema/authorization review before applying it to an existing project.
The application anonymous key cannot apply DDL. Hosted application requires an authenticated administrator and verification against the actual legacy schema; pushing SQL to GitHub alone does not install it.

Embedded PostgreSQL checks validate the migration and RLS statements locally. They do not replace a complete Supabase stack or concurrent HTTP requests. Fresh-stack pgTAP and two-account/concurrent-quota tests are supplied in CI and under `tests/integration`.

Real Google redirects, HTTPS/WebRTC/TURN, mobile reconnects, operator backups/retention, and deployment capacity need acceptance checks on the configured host. Native live inference executes in the server process; a hard native hang cannot be forcibly interrupted like an uploaded-video child process. Per-process concurrency limits are not a distributed global quota.

Clinical/biomechanical validity, diverse camera/body coverage, false-clean rates, and real-world model quality require consented, independently reviewed data. The repository tests establish software behavior, not medical accuracy. No expert dataset or accuracy evidence was fabricated.

See `TESTING_REPORT_2026-12-08.md` for current commands, exact observed results, and environment limitations.
