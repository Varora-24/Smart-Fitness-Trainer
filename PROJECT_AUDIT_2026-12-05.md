**Smart Fitness Trainer / Arogya Vision — detailed project audit**

Audit date: 5 December 2026. Repository: [Varora-24/Smart-Fitness-Trainer](https://github.com/Varora-24/Smart-Fitness-Trainer). Reviewed commit: `3cc3faeb9e93db6638aba407b3db3a92973a000c` on `main`. A successful `git ls-remote` confirmed that the local tracked checkout matches the public repository's HEAD and main branch. Existing untracked screenshots and `project_deep_dive.md` were preserved and were not treated as repository source.

**Assessment: the project needs security, tracking correctness, and session lifecycle fixes before it is ready for dependable multi-user production use.** Its shared processing pipeline and separated tracking/data modules provide a useful foundation, but passing unit checks currently do not establish that authentication, saved history, form judgments, or all advertised video modes work correctly together.

This is a source and local behavior audit. It covers the Streamlit pages, desktop entry point, tracking and ML code, authentication/database wrappers, dependencies, Docker configuration, CI, tests, and documentation. No production service was modified, no real OAuth login or Supabase authorization attack was attempted, and no credentials are reproduced here. Camera accuracy, deployed database policies, deployment capacity, browser compatibility, and live CI status remain outside the verified results described below.

**Most urgent findings**

| ID | Priority | Finding | Evidence status |
|---|---|---|---|
| F01 | High | A shared latest-workout file exposes one user's metrics to another | Confirmed source data flow |
| F02 | High | OAuth callbacks accept an unbound code/verifier pair | Reproduced with stubbed auth provider |
| F03 | High | A push-up with known bad posture receives a clean label | Reproduced against actual tracker |
| F04 | High | Resting before a fast rep defeats the tempo gate | Reproduced against actual tracker |
| F05 | High | Live persistence reads authentication state from threads without Streamlit context | Confirmed application and installed-library source |
| F06 | High | Hold-based yoga video analysis crashes before displaying results | Reproduced actual page assignments |
| F07 | High remediation priority | The installed dependency scan reports advisories; the Pillow constraint blocks the reported fix | New scan of existing environment; exploit reachability not established |

High means a material privacy/security problem, a core feature that fails for its supported flow, or a seriously misleading tracking result. Medium means a substantial correctness, reliability, availability, or maintainability problem. Severity is an engineering prioritization, not a CVSS calculation. Deployment-dependent authorization concerns are identified separately rather than presented as proven breaches.

**Validation performed**

| Check | Result | What it establishes |
|---|---|---|
| Public Git main/HEAD comparison | Exact match at `3cc3fae` | Reviewed source matches the linked repository at audit time |
| `ruff check core app main.py tests setup.py` | Passed | Selected tracked Python sources meet the configured lint rules |
| Full `pytest -q` | Blocked during collection | Windows Application Control blocked scikit-learn's `_predictor` native DLL while importing `skops`; no full-suite pass is claimed |
| Pytest excluding frame-pipeline, video-analysis, and webcam-retry test files | **62 passed in 6.86 seconds** | Remaining collected tests pass in the existing Python 3.11 environment |
| `pip check` | Passed | Installed package metadata has no declared dependency conflicts; this does not establish security or native importability |
| Mypy on core, Home, and main | Blocked | Windows Application Control blocked Mypy's native module; no type-check pass is claimed |
| `bandit -r core app -ll` | No medium/high findings; 5 low findings counted | This configured static scan did not identify the application-specific flaws below |
| Fresh `pip-audit --local` | **71 advisory records across 5 installed packages** | Known-advisory matches in the existing environment, not 71 distinct exploitable application bugs |
| Focused behavior reproductions | Tracker, application, and OAuth harnesses completed | Specific defects below can be reproduced without production credentials |
| Public GitHub Actions API | Rate limited | Recent hosted workflow outcomes could not be verified |

The focused harnesses use synthetic inputs and isolate selected page classes/assignments using Python AST. Heavy camera/provider dependencies are stubbed where stated. They exercise the application's actual relevant logic, but they are not end-to-end camera, browser, or provider security tests. The tracker harness uses an import-only OpenCV stub with every update set to `draw=False`; it does not substitute the tracking math. The yoga aggregation reproduction supplies six angle results explicitly.

Evidence files are available locally: [tracking script](C:/Projects/SmartTrainer/scratch/audit_tracking_reproductions_2026_12_05.py), [tracking output](C:/Projects/SmartTrainer/scratch/audit_tracking_reproductions_2026_12_05.txt), [application script](C:/Projects/SmartTrainer/scratch/audit_application_reproductions_2026_12_05.py), [application output](C:/Projects/SmartTrainer/scratch/audit_application_reproductions_2026_12_05.txt), [OAuth script](C:/Projects/SmartTrainer/scratch/audit_auth_reproduction_2026_12_05.py), [OAuth output](C:/Projects/SmartTrainer/scratch/audit_auth_reproduction_2026_12_05.txt), and [dependency scan JSON](C:/Projects/SmartTrainer/scratch/audit_dependencies_2026_12_05.json). `scratch/` is Git-ignored; these are local audit artifacts.

**F01 — High: latest-workout metrics cross user boundaries**

Evidence: [Live Trainer line 199](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:199) writes to the process-wide `last_session.json`; [History line 84](C:/Projects/SmartTrainer/app/pages/2_History.py:84) reads that same path for every authenticated user. The file contains exercise, rep counts, calories, duration, and form metrics, with no owner identifier or ownership check. The desktop entry point also writes this path.

Trigger: user A ends a live workout, then user B opens History on the same deployment. B's “Last Session Overview” displays A's metrics. Database RLS does not protect a shared filesystem file. Replace this view with a query for the authenticated user's latest finalized session, and remove shared files from the web data path. Verify with two separate user sessions, including after logout/login and concurrent use.

**F02 — High: OAuth callback state is not bound to the initiating browser**

Evidence: [auth.py line 148](C:/Projects/SmartTrainer/core/utils/auth.py:148) accepts a PKCE verifier from query parameters. If absent, the callback can retrieve one using a query-supplied `vid` at line 158. The resulting code is exchanged and its account is adopted at line 167 without checking browser-owned login state.

The read-only harness started with empty session state and attacker-labelled `code` and `verifier` query values. The function forwarded both into the token exchange and adopted the account returned by the fake provider. This confirms missing application state binding. A real login-CSRF attack additionally requires a valid, unconsumed provider code/verifier pair; provider issuance was not tested.

Remove URL-supplied verifiers and bind a short-lived, single-use login transaction to the browser that initiated it. A random transaction identifier alone does not provide that binding when any browser may consume it. Keep the verifier on the trusted side, validate state before exchange, expire abandoned transactions, and test that a callback copied into a second browser cannot log that browser into the originating account.

**F03 — High: known bad posture can be certified as a clean rep**

Evidence: [exercises.py line 400](C:/Projects/SmartTrainer/core/tracking/exercises.py:400) lets other weighted dimensions compensate for zero posture quality. The stability gate at line 432 checks change from the starting posture rather than whether that posture itself is acceptable.

Reproduction: feed a complete push-up elbow cycle, `170° → 80° → 170°`, with torso alignment fixed at `130°`, below the configured `155°` minimum. Actual result: `bad_posture=True`, score `79.3`, `last_rep_was_clean=True`, and `failed_gates=[]`, with a posture feature of zero. The application can therefore recognize a posture error and still praise the rep as clean.

Require essential posture validity throughout the rep, with a defined tolerance for transient estimation noise. Keep relative stability as a separate signal. A regression should assert that sustained invalid alignment cannot become clean because symmetry or ROM is high.

**F04 — High: idle time defeats the minimum movement-duration gate**

Evidence: [exercises.py line 314](C:/Projects/SmartTrainer/core/tracking/exercises.py:314) changes rep stage without starting a movement timer. Duration at line 410 is measured from initialization or the last completed rep, and the timer resets after completion at line 498.

Reproduction: initialize a curl at video time zero, wait ten seconds, then feed a rapid movement lasting under 0.3 seconds. Actual recorded duration: `10.19 seconds`; tempo failure: `False`; score: `99.0`. Waiting is counted as controlled movement. Idle samples also influence accumulated metrics.

Introduce explicit rest, movement-start, turnaround, and completion states. Measure rep duration from movement onset, expire partial reps after visibility gaps, and compute speed from angle change divided by elapsed sample time. Test pauses before and between rapid repetitions without backdating private timers.

**F05 — High: live workout database writes lose user authentication in background threads**

Evidence: [Live Trainer line 53](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:53) reads `st.session_state` inside the WebRTC processor constructor. The installed `streamlit-webrtc` calls its processor factory on its offer-processing thread. The separately created inference worker also calls into [session_tracker.py line 83](C:/Projects/SmartTrainer/core/data/session_tracker.py:83), [db.py line 122](C:/Projects/SmartTrainer/core/data/db.py:122), and [auth.py line 31](C:/Projects/SmartTrainer/core/utils/auth.py:31) to obtain the current user session.

Neither application worker receives a Streamlit script context. The installed Streamlit implementation returns mock session state when that context is missing. Consequently, the initial session can use `user_id=None` and an anonymous Supabase client, and per-rep writes also lack the intended authenticated session. Correct ownership policies reject these operations; the deployed database was not contacted to measure the resulting errors.

Capture the authenticated identity and an appropriate persistence interface on the Streamlit script thread and pass them explicitly into the processor. Avoid looking up UI session state from inference workers. Handle token lifecycle through the persistence boundary, queue writes with bounded retries, and test that a live session and all its reps reach only their actual owner's records under enforced RLS.

**F06 — High: hold-based yoga video analysis crashes before results**

Evidence: [Video Analysis line 96](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:96) defines `kcal_per_rep` only in dynamic-exercise mode, while line 339 uses it unconditionally. Executing the actual result assignments with the yoga branch's empty summary raises `NameError: kcal_per_rep is not defined`.

Every successfully processed fresh yoga analysis reaches this undefined variable before its yoga-specific dashboard. Split dynamic and yoga result calculations, with distinct result models for rep and hold metrics. Add a page-level test that selects yoga, analyzes a small clip or fake capture, and reaches the results/download flow.

**F07 — High remediation priority: known dependency advisories and a blocked Pillow upgrade**

The fresh scan of the existing local environment returned the following. Record counts include duplicates and aliases; there are 61 unique advisory IDs, which still do not necessarily represent 61 unique vulnerabilities.

| Installed package | Installed version | Advisory records | Fix versions reported by the scan |
|---|---|---:|---|
| Pillow | 12.3.0 | 42 | 13.0.0 |
| GitPython | 3.1.62 | 6 | 3.2.0 / 3.2.1, depending on advisory |
| dnspython | 2.8.0 | 2 | 2.9.0 / 2.9.2, depending on advisory |
| pip | 24.0 | 12 | Up to 26.2.0, depending on advisory |
| setuptools | 65.5.0 | 9 | Up to 84.1.0, depending on advisory |

Pip and setuptools are installation/build toolchain findings. GitPython and dnspython reflect the installed transitive environment, and may resolve differently in a fresh install. No new environment was installed, no exploit reachability was established, and the JSON should be consulted for each advisory's description and affected versions.

The directly actionable repository constraint is [requirements.txt line 32](C:/Projects/SmartTrainer/requirements.txt:32): `pillow>=12.3.0,<13.0.0`. The installed, pinned Streamlit 1.58.0 metadata also requires `pillow<13`. The scan reports Pillow 13 as the fix, so a plain Pillow upgrade cannot satisfy the current dependency graph. Find and test a compatible Streamlit/dependency upgrade path, or document time-bounded mitigations while replacing the blocking component. Upgrade and lock a tested graph, rerun a fresh-environment audit, and assess each advisory rather than treating scanner counts as an exploit count.

**F08 — Medium: stopping or reconnecting a camera retains worker threads and models**

Evidence: [Live Trainer line 44](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:44) and [Yoga line 82](C:/Projects/SmartTrainer/app/pages/6_Yoga.py:82) set `_worker_running=True` and start bound-method daemon loops. No path clears that flag or overrides the processor's `on_ended` cleanup hook.

An isolated execution of the actual live processor class with fake heavy dependencies created and discarded three processors. After garbage collection, all three extra workers and all three processor objects remained. The bound worker retains the pipeline and its model. Add explicit stop signaling, bounded thread joins, model closure, and frame-buffer release on stream end, disconnect, logout, and failure. Repeated start/stop should return thread and model counts near baseline.

**F09 — Medium: uploaded-video mismatch warnings always vote for squats**

Evidence: [Video Analysis line 280](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:280) collects at most 90 samples. [exercise_classifier.py line 67](C:/Projects/SmartTrainer/core/tracking/exercise_classifier.py:67) starts with `squats`, and lines 103–118 require two 90-frame windows before switching.

Actual classifier reproduction: 90 frames of unequivocal shoulder-press signals returned `squats` 90 times; the correct candidate had only one pending window. Whenever usable samples exist, the page therefore interprets default-state votes as 100% squat confidence, falsely warning on non-squat clips. Provide a batch classification API or an explicit unknown/warming-up state, require enough evidence, and distinguish vote share from calibrated confidence.

**F10 — Medium: exercise changes corrupt database session attribution**

Evidence: [FramePipeline.set_exercise line 126](C:/Projects/SmartTrainer/core/tracking/frame_pipeline.py:126) replaces the tracker but preserves aggregate `WorkoutSession` counters. [Live Trainer line 175](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:175) creates a new database session and overwrites the active session ID without finalizing the old row. The desktop switch follows the same pattern.

Five squats then three curls can leave the squat row at zero while the curls row receives a summary of eight mixed reps. Zero-count rows disappear from normal history. Automatic detection can also change the exercise without updating the database grouping. Define one workout with child exercise segments, or finalize and reset each exercise session consistently. Store canonical exercise keys separately from display labels and reconcile aggregate counts with saved reps.

**F11 — Medium: “End Session” neither stops collection nor makes export idempotent**

Evidence: [Live Trainer line 183](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:183) snapshots and exports while the stream, worker, and session clock continue. [session_tracker.py line 124](C:/Projects/SmartTrainer/core/data/session_tracker.py:124) appends all retained feature rows every time export runs.

Repeated end clicks can export duplicate training rows, and further movement changes the supposedly completed session. Introduce a synchronized finalization operation: stop accepting frames, finish in-flight work, freeze the clock, flush persistence, save one immutable result, and mark export progress or use stable rep IDs. Repeated finalization should return the same result without adding duplicate records.

**F12 — Medium: yoga averages can hide a completely failed required joint**

Evidence: [yoga_tracker.py line 156](C:/Projects/SmartTrainer/core/tracking/yoga_tracker.py:156) uses mean alignment alone to permit a hold; the `all_in_range` result changes only feedback.

For mountain pose, five ideal checks and one completely wrong arm angle score `83.3%`, above the 75% threshold. The tracker reports a valid hold while also saying “Relax your right arm to your side.” Essential requirements should have individual gates, with explicit tolerances. The stricter Surya tracker already requires no failed checks for strict steps and provides a useful consistency reference.

**F13 — Medium: unobserved joints are treated as reliable posture and symmetry evidence**

Evidence: [exercises.py line 350](C:/Projects/SmartTrainer/core/tracking/exercises.py:350) checks visibility of primary arm/leg chains, while posture at line 235 uses additional landmarks and averages both sides. A curl detector with both hips at visibility zero still passes the visibility gate. When one primary side is hidden, the visible angle is mirrored into both sides at lines 212–219, producing apparent symmetry without observing both limbs. Yoga/Surya scoring uses coordinates without equivalent per-check confidence gating.

Check confidence for every evaluated chain. Track observed and inferred measurements separately, display unavailable symmetry when only one side is visible, and invalidate or suspend a rep after a defined occlusion interval. Test side views, hidden hips/ankles, and a user leaving and re-entering the frame.

**F14 — Medium: lunge tracking applies bilateral rules to an asymmetric exercise**

Evidence: [exercises.py line 225](C:/Projects/SmartTrainer/core/tracking/exercises.py:225) averages both knees; [config.py line 265](C:/Projects/SmartTrainer/core/utils/config.py:265) requires that average below 110° for lunges. The generic symmetry score also penalizes unequal knee angles.

Reproduction: standing `170°/170°`, then a split lunge `90°/170°`, then standing produces zero reps because the deepest average is 130°. Track the active/front leg and stance explicitly, evaluate the rear leg against its own requirement, and compare left/right performance across repetitions rather than demanding equal simultaneous knee angles.

**F15 — Medium, conditional on a trained model: blended scores contradict quality gates**

Evidence: [frame_pipeline.py line 74](C:/Projects/SmartTrainer/core/tracking/frame_pipeline.py:74) blends rule and model scores. Session clean/bad counts use the original rule decision at line 244, but exported labels use the blended score at line 252.

A failed-gate rule score of 45 blended with ML score 100 becomes 67, above the clean threshold of 60. The same rep can count as bad in the session while being exported as `good_rep`. Preserve mandatory gates after model blending, and create one final decision object used by counters, UI, coaching, storage, and training export. Test this boundary explicitly with a fake model returning a high probability.

**F16 — Medium: video timing and control metrics depend on processing speed or source FPS**

Evidence: [session_tracker.py line 54](C:/Projects/SmartTrainer/core/data/session_tracker.py:54) uses wall time for duration and RPM even when a video tracker receives media timestamps. [main.py line 72](C:/Projects/SmartTrainer/main.py:72) creates a live-mode pipeline for `--source path`, and line 96 does not pass actual FPS. [Video Analysis line 243](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:243) writes all input frames at `min(src_fps, 30)`. [exercises.py line 228](C:/Projects/SmartTrainer/core/tracking/exercises.py:228) measures control as degrees per frame.

Consequences: faster servers report shorter uploaded workouts and higher RPM; desktop video tempo changes with inference speed; a 60 FPS, 10-second input becomes a 20-second output; identical motion can receive different control scores at different frame rates. Use a media clock for offline analysis and a monotonic acquisition clock for live analysis, normalize derivatives by elapsed time, and either preserve writer FPS or subsample consistently. Verify the same movement at 10/15/30/60 FPS and different simulated processing speeds.

**F17 — Medium: yoga video “Duration Held” includes incorrect alignment**

Evidence: [Video Analysis line 268](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:268) includes every frame with alignment greater than zero; line 349 divides that count by source FPS and calls it held duration. Meanwhile `YogaPoseTracker` uses wall-clock hold timing, without source media timestamps.

After fixing F06, badly aligned frames can still inflate the held-time metric, and completion can depend on server speed. Separate detected duration, valid aligned duration, longest uninterrupted valid hold, and completion. Calculate each from media timestamps, with confidence and essential joint checks included. A ten-second clip below the valid threshold should report zero valid hold time.

**F18 — Medium: accepted nutrition inputs yield invalid or inconsistent targets**

Evidence: [Nutrition page line 49](C:/Projects/SmartTrainer/app/pages/4_Nutrition.py:49) accepts broad independent ranges and ages 10–120. [nutrition.py line 80](C:/Projects/SmartTrainer/core/data/nutrition.py:80) applies a fixed deficit and clamps only negative carbohydrates.

Verified examples using accepted inputs: 30 kg, 100 cm, age 120, female, sedentary, fat loss produces `-303 kcal/day` and `-8 g fat`. At 150 kg with the other inputs unchanged, the target is `1,137 kcal` while the rounded macros contain `1,488 kcal`. An accepted age-10 example produces `357 kcal/day` with the fixed fat-loss adjustment. Existing disclaimers do not make these outputs mathematically valid.

Validate the intended population and plausible input combinations; avoid applying an adult deficit formula automatically to children. Allocate protein, fat, and carbohydrates under a feasible energy constraint and reject inputs that cannot produce a supported estimate. Add invariants for non-negative output and macro energy matching the stated target within rounding tolerance. Have the supported ranges and guidance reviewed by an appropriate nutrition professional.

**F19 — Medium: upload quota enforcement is not atomic**

Evidence: [db.py line 213](C:/Projects/SmartTrainer/core/data/db.py:213) checks usage, while line 230 records usage in a separate request. Recording errors are swallowed, and [Video Analysis line 165](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:165) continues.

Concurrent requests can pass the same pre-increment count. A successful eligibility check followed by a failed insert permits unrecorded work. Use one transactional reservation RPC that checks ownership and quota and records the attempt atomically. Analysis should start only after a confirmed permit. Test concurrent submissions and failure between checking and recording.

**F20 — Medium: upload limits do not bound actual decoded work**

Evidence: [Video Analysis line 187](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:187) trusts frame-count/FPS metadata for its duration check; line 255 then decodes until EOF with no work deadline, maximum decoded frame count, or input dimension limit.

A high-FPS clip can contain far more inference work within 90 seconds; misleading metadata can bypass the intended duration bound. File size alone does not cap decoded memory or CPU cost. Enforce validated dimensions, supported finite FPS, decoded frame/time limits, wall-clock timeout, and bounded simultaneous jobs. Large work should run in cancellable workers. Verify these limits with synthetic captures and controlled oversized media, not against the public deployment.

**F21 — Medium: persistence can silently omit data while the UI reports success**

Evidence: video processing starts without a database session ID and creates its row only at [Video Analysis line 516](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:516). The collected per-rep feature rows are not subsequently saved. The page reports success even when `save_session` returns zero. [db.py line 104](C:/Projects/SmartTrainer/core/data/db.py:104) logs failed updates without returning failure; profile writes similarly swallow errors before the Nutrition page says “Profile saved!”. Per-rep writes launch untracked daemon threads at line 139 with no flush or retry.

Uploaded aggregate history and per-rep history therefore diverge, save failures can look successful, and shutdown can lose pending writes. Return structured persistence outcomes, persist each rep with a stable idempotency key, use a bounded queue/batch writer, and confirm a durable flush on finalization. Distinguish locally analyzed, pending sync, saved, and failed states in the UI.

**F22 — Medium: live yoga statistics and completion UI do not refresh during practice**

Evidence: [Yoga line 298](C:/Projects/SmartTrainer/app/pages/6_Yoga.py:298) reads metrics, hold progress, guide state, and completion in ordinary top-level Streamlit code. The only repeating fragment is [ui_utils.py line 105](C:/Projects/SmartTrainer/core/utils/ui_utils.py:105), which refreshes the voice bridge alone. Video processing does not rerun the entire page.

The annotated video may change while adjacent “Live Stats,” step guides, and session completions remain stale until another widget causes a rerun. Use a periodic fragment for a synchronized processor snapshot and consume completion events once. Test a complete hold and Surya step progression without touching another control.

**F23 — Medium: error-path cleanup does not release native video resources**

Evidence: [Video Analysis line 290](C:/Projects/SmartTrainer/app/pages/3_Video_Analysis.py:290) releases capture/writer only on the normal processing path. Its `finally` block at line 528 deletes paths and a pipeline reference without releasing capture/writer or explicitly closing pose detectors.

An exception during decoding, inference, or writing can retain native handles and temporary files. Windows can reject file deletion while those handles remain open, potentially masking the original exception. Initialize all resource references before entering the try block; release/close each in finally before deleting files; verify that a writer opened successfully; make cleanup independently exception tolerant. Inject failures at each acquisition stage and check handles/files are released.

**F24 — Medium: the Docker build context includes local runtime data and configuration**

Evidence: [Dockerfile line 33](C:/Projects/SmartTrainer/Dockerfile:33) copies the whole context. [.dockerignore](C:/Projects/SmartTrainer/.dockerignore:1) omits `.streamlit/secrets.toml`, `venv*`, runtime datasets/databases, logs, `last_session.json`, scratch files, and other local artifacts. `.gitignore` does not constrain Docker builds.

A build from this working folder can package user workout data, development environments, and local configuration. The current local Streamlit configuration contains only Supabase URL/anonymous-key entries; those identifiers are designed to be public, so this audit does not claim an established privileged-secret leak. The broader inclusion behavior is still wrong and becomes dangerous if privileged configuration is later added.

Use an allowlisted build context or complete exclusions, inject configuration at runtime, exclude generated data, and inspect built image contents. Also use a non-root runtime user, separate development dependencies, and remove unnecessary compiler/build tooling from the final image. Compose's whole-project mount should be identified as a development configuration.

**F25 — Medium: vulnerability exceptions can hide unresolved risk indefinitely**

Evidence: [security.yml line 41](C:/Projects/SmartTrainer/.github/workflows/security.yml:41) suppresses 18 advisory IDs with broad comments. There is no per-exception owner, package/version scope, expiry, or remediation tracking.

A successful job does not mean the dependency graph has no known advisories. Record each accepted exception with rationale, actual exposure, compensating controls, owner, and expiry; retain machine-readable scan results as CI artifacts. Prefer upgrading the dependency/toolchain or separating build-tool scans over broad permanent suppression. Recheck exceptions when dependency constraints change.

**High-priority deployment verification gap: database authorization cannot be reproduced from the repository**

The primary authorization boundary is Supabase RLS, but no tracked SQL schema/migrations, table policies, or `consume_oauth_verifier` RPC definition are present. [db.py line 148](C:/Projects/SmartTrainer/core/data/db.py:148) and line 176 rely on RLS without applying the supplied `user_id` as a query filter; updates at line 103 filter only by session ID. This can be correct when the database enforces ownership. It becomes unsafe under missing/misconfigured policies or an inappropriate privileged client.

This is **not evidence that the deployed database leaks data**. The repository alone cannot prove its claim that users can only read/write their own information, and a clean clone cannot recreate the backing service. Track migrations for tables, relationships, grants, RLS policies, indexes, quota reservation, and OAuth-state consumption. Verify two-user and anonymous access for SELECT/INSERT/UPDATE/DELETE on profiles, sessions, reps, and upload logs. Explicitly protect reps through their owning session and make OAuth-state consumption atomic and expiring. Keep service-role credentials out of user-facing client paths.

**Architecture, model quality, and product improvement opportunities**

- **Make lifecycle and result ownership explicit.** Introduce typed `Workout`, `ExerciseSegment`, `RepResult`, and `HoldResult` objects, a clock interface, a persistence interface, and processor lifecycle methods. Keep the tracking engine independent of Streamlit and database session lookup. Streamlit should render immutable snapshots and send commands through a synchronized interface instead of replacing mutable tracker state while inference runs.
- **Validate the model independently.** [train_model.py line 34](C:/Projects/SmartTrainer/core/ml/train_model.py:34) trains on only four aggregated metrics. Labels originate from rule scores and can be overwritten by blended model outputs, so model accuracy primarily measures imitation of its own labels. Random row splits at line 63 and standard CV at line 76 do not separate participants/sessions. Collect consented expert-labelled examples, preserve participant/session/camera metadata, include exercise/tempo/confidence features, and hold out entire participants and sessions. Report precision/recall for bad form, count error per exercise, false-clean rate, and confidence calibration. Do not equate rule-label agreement with biomechanical validity.
- **Handle unsupported and uncertain observations.** Add explicit unknown/low-confidence states, camera-view checks, occlusion timeouts, and abstention from a form judgment when essential landmarks cannot be measured. Calibrate thresholds using diverse body proportions, clothing, lighting, camera positions, and movement ranges.
- **Finish extension-specific scoring.** `_compute_rom_score` assumes smaller angles are better, while shoulder press completes on extension. Align its ROM score, configured target, gate, and coaching. Timed fallback Surya steps should be shown as guided elapsed steps rather than presenting a fixed 100% as a measured alignment result.
- **Make installation reproducible.** Lock a compatible dependency graph and declare Python support explicitly. Several ranges are open-ended, while `setup.py` declares neither runtime requirements nor Python bounds. Split training/dev dependencies from runtime; review unused FastAPI/uvicorn, PostgreSQL, bcrypt, and other legacy requirements against current imports. Test a clean install and a minimal Docker build. Python 3.11 is what CI tests; the README's broad `3.11+` promise is not a verified compatibility matrix.
- **Improve WebRTC deployment reliability.** The app configures STUN only. Evaluate TURN for users behind restrictive NAT/firewalls, HTTPS/camera permissions, mobile browsers, and reconnect behavior. Measure actual end-to-end frame age, not just worker processing FPS. Set resource/concurrency budgets based on measured per-session inference cost.
- **Correct privacy and storage expectations.** [Live Trainer line 103](C:/Projects/SmartTrainer/app/pages/1_Live_Trainer.py:103) says it runs entirely in the browser session, while frames are handled by server-side Python inference. Explain server processing accurately, retention, shared training export, and who can access stored metrics. Add per-user export/delete and an account/data-retention workflow. Avoid pooling everyone's features into one CSV without an explicit data policy and concurrency-safe storage.
- **Make history and results truthful.** History fetches at most 200 sessions but labels aggregates as totals/lifetime. Show the selected date range or compute true aggregates on the server. Preserve analysis results/downloads across ordinary reruns; the current Analyze-button guard stops the page when the button is no longer pressed. Add yoga holds/sequences to history if “workout history” is intended to include all modes.
- **Reduce maintenance drift.** Resolve bundled model paths relative to package resources rather than the current working directory. Remove or consolidate the unused second classifier in `setup_mode.py`, ignored pose constructor parameters, stale pickle/training commands, old module-name comments, and unused UI assets after verifying references. Document the actual two-stage rep state machine rather than a richer sequence that the code does not implement.
- **Improve operational visibility.** Use structured session/job IDs in logs without secrets, counters for dropped frames/failed writes, bounded retries, and visible camera/model/persistence failure states. Record inference latency percentiles, resident memory per stream, queue depth, and job cancellation/cleanup outcomes. Add backup/restore and migration procedures for the database.

**Test coverage that would catch the current failures**

The existing tests cover useful arithmetic, mocked auth wrappers, tracker initialization, and simple pipeline behavior. The video tests feed blank frames and assert summary structure; they do not execute the Streamlit page branches. Quality-gate tests backdate `_rep_start_time`, hiding the idle-time defect. There are no repository-supplied RLS integration tests or reproducible real-video corpus for the broader accuracy claims.

Prioritize these behavior tests when implementing fixes:

| Test group | Required cases |
|---|---|
| Privacy/auth | Two users' latest summaries; copied OAuth callback rejected in a different browser; expired/reused login transactions; logout during streaming |
| RLS/persistence | Anonymous rejection; user A cannot read/write user B; authenticated worker writes; quota reservation concurrency; partial failures; finalization flush and idempotency |
| Form correctness | Sustained bad posture cannot be clean; rapid rep after rest; unilateral lunges; hidden posture landmarks; opposite-pose return after occlusion; ML cannot override mandatory gates |
| Yoga/video | Yoga page reaches results; one essential check fails; valid versus detected hold time; batch classifier warm-up; 60 FPS output timing; corrupt/incomplete metadata; writer/decoder failure cleanup |
| Lifecycle/UI | Repeated camera start/stop returns resources to baseline; end stops counters; switching exercises preserves attribution; yoga metrics/completion refresh without unrelated widget actions |
| Nutrition | Supported population validation; non-negative values; macro energy conservation; malformed stored profile; persistence failure does not display saved |
| Accuracy/performance | Consented labelled clips across all exercises/views/FPS; ground-truth count error and false-clean rates; simultaneous users; bounded memory/latency; reconnect and TURN/network conditions |

Avoid relying on a single coverage percentage. The most useful additions exercise boundaries between the tracker, authenticated persistence, page branches, and lifecycle operations.

**Recommended implementation order**

| Stage | Work | Completion criterion |
|---|---|---|
| 1 — Before broader multi-user use | F01/F02 privacy and OAuth; F03/F04 quality decisions; F05 authenticated worker persistence; F06 yoga crash; triage F07; version and verify RLS | Two-user isolation and callback-binding checks pass; known invalid motion cannot be clean; live records save under enforced ownership; yoga analysis completes |
| 2 — Reliability and data integrity | F08–F11 lifecycle/classification/session grouping; F19–F23 quota/work caps/storage/cleanup; synchronized snapshots | Reconnect/end/switch/error tests pass, no retained workers, no duplicate exports, durable correctly attributed records, bounded work |
| 3 — Measurement correctness | F12–F18 yoga/confidence/lunge/ML/timing/nutrition | FPS-independent timing, valid hold metrics, consistent classifications and feasible nutrition outputs |
| 4 — Repeatable releases and measured quality | F24/F25 container/security workflow; dependency lock; independent dataset; operations/privacy/docs | Clean reproducible build, reviewed vulnerability exceptions, measurable accuracy/performance targets, documented data lifecycle |

**What is already working in the project's favor**

The tracking pipeline is shared between entry points, most thresholds live in a central configuration module, and nutrition calculations are separated into pure functions. The code uses Supabase's query builder and profile-field allowlisting; Git ignores local secrets; upload eligibility queries fail closed on query errors; video output is streamed to disk; temporary-file cleanup is attempted; model loading uses `skops` with a conservative trust check; and CI includes cold-install tests, lint/type checks, Bandit, and Gitleaks. These are useful foundations to preserve while correcting the behavior above.

The existing README and testing report should be updated after these fixes with a reproducible commit, dataset/fixtures, exact commands, current pass counts, and measured limitations. This audit does not validate the historical performance numbers or the README's production-security claims.

Only this report and local audit evidence were added for the audit. No application fixes, commits, pushes, credential changes, or deployments were performed.
