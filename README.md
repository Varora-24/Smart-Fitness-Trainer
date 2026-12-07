# Arogya Vision — Smart Fitness Trainer

Python computer-vision coaching for five dynamic exercises, yoga holds, and a guided Surya Namaskar sequence. The app provides live camera coaching, bounded uploaded-video analysis, account-specific history, and adult nutrition estimates.

Camera/video inference runs on the application server using the bundled MediaPipe pose model. It is not browser-local inference. Scores are estimates of observable geometry, not a diagnosis or a guarantee of safe exercise.

## Setup

Use Python **3.11 or 3.12** from this repository checkout. The dependency graph is hash-locked; optional ML training is separate from ordinary inference.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade 'pip>=26.3' 'setuptools>=84.1.0'
pip install --require-hashes -r requirements.txt
```

Linux needs `libgl1 libglib2.0-0 libgomp1 libgles2 libportaudio2`. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and configure your Supabase project, or supply the same names through environment variables. Never use a Supabase service-role key in the app.

**Apply the versioned database migration before using saved profiles, history, or uploads.** See [Supabase setup, migration, RLS tests, and Google configuration](supabase/README.md). The app deliberately shows save/eligibility failures if its required RPCs have not been installed. Existing deployments need a schema review and backup before migration; no app startup changes database policies automatically.

```sh
streamlit run app/Home.py
```

Email sign-in uses Supabase Auth. Google sign-in uses an expiring browser-bound handoff: keep the original tab open, open the generated Google link in a new tab, then return to the original tab. It requires a configured `OAUTH_REDIRECT_URL` and one app process or sticky routing. Copied callbacks cannot authenticate an unrelated browser. See the Supabase guide for routing limitations.

## Workouts and data

- Live processors use a synchronized lifecycle, process only the latest queued frame, and release their pose detector on stop/disconnect. End a workout to freeze its result. Finalized aggregates and reps save together with a stable retry ID from the authenticated UI thread.
- Exercise changes stay within one workout; each rep retains its actual exercise key. Mixed workouts are labelled accordingly. Yoga practice changes start a new workout, and yoga holds are included in history.
- Rep judgments enforce observed posture, movement tempo, range of motion, and stability. Occlusion/gaps invalidate an incomplete rep. Symmetry is unavailable when both sides cannot be measured or for an intentionally asymmetric lunge.
- Yoga validity requires every configured joint check and sufficient confidence. Timed Surya fallback steps are guided intervals; they do not claim measured alignment.
- Uploaded clips are limited to 100 MB, 90 seconds, 4K input, 120 FPS and 10,800 decoded frames. Isolated workers have an enforced deadline and bounded output; at most two analyses run per app process. Temporary videos are removed after processing. Downloadable results remain only in the signed-in tab until cleared/logout; saving history stores metrics, not source or annotated video.
- Live inference buffers measurements without writing a shared training CSV. Rep CSV download is explicit and private. Desktop CSV export is opt-in. Automatic labels are marked as rule/model output and are not expert training labels.
- History uses owned database records, labels its recent-session window, and provides saved-data export and deletion. Saved-data deletion does not delete the Auth login; contact the deployment owner for account deletion. Hourly abuse records and backups have separate retention, described in the Supabase guide. Operators must publish their actual retention and backup policies.
- The nutrition calculator supports adult formula estimates in declared ranges. It rejects unsupported populations, unspecified formula coefficients, and infeasible macro budgets. Its numeric limits are application scope, not clinical safety thresholds.

## Desktop

```sh
python main.py --source webcam
python main.py --source path/to/workout.mp4
# Explicit local training-measurement export:
python main.py --source webcam --export my_workout.csv
```

Keys: `s` squats, `p` push-ups, `c` curls, `l` lunges, `h` shoulder press, `a` automatic detection, `d` debug, `q` finish. Desktop analysis does not require cloud authentication or write global last-session files. Recorded-video timestamps/FPS drive analysis independently of inference speed. Optional desktop speech requires `pyttsx3` and an OS speech engine; browser speech uses the Web Speech API.

## Deployment

```sh
# Set SUPABASE_URL and SUPABASE_ANON_KEY in the environment first.
docker compose up --build
```

The image copies allowlisted source/model files, excludes local secrets and workout artifacts, installs only runtime dependencies, and runs without root. Compose uses a read-only root filesystem and temporary scratch storage. Supply HTTPS through the hosting platform/proxy. Configure TURN for restrictive networks using `TURN_URL`, `TURN_USERNAME`, and `TURN_CREDENTIAL`; STUN alone will not connect every network. `SMARTTRAINER_MAX_LIVE_STREAMS` defaults to two per process. Capacity limits are per process; size replicas and shared admission control for your deployment.

Before rollout, run local database integration tests and validate real Google sign-in, camera start/stop/reconnect, mobile browsers, TURN, actual concurrency, and backups. Production credentials, routing and database changes are not exercised by unit tests.

## Verification

See the [current remediation record](AUDIT_REMEDIATION_2026-12-08.md) and
[verification results and limits](TESTING_REPORT_2026-12-08.md).

```sh
pip install --require-hashes -r requirements-dev.txt
pytest -q
ruff check core app main.py tests setup.py
mypy core app main.py --ignore-missing-imports
bandit -r core app -ll
pip-audit -r requirements.txt --disable-pip --no-deps
```

Local Supabase tests are opt-in; see `supabase/README.md`. CI includes Python 3.11/3.12 unit/type checks, an installed-wheel resource and native-inference smoke test, a Docker build/health check, a fresh local Supabase stack with two-user/concurrent-quota tests, an unsuppressed runtime dependency audit, and secret scanning.

Wheels include the bundled pose model, its source/license notice, and application image/CSS assets. Install the locked runtime dependencies first; the wheel does not resolve an alternate dependency graph. To verify a distribution, build it with `python -m pip wheel . --no-deps --wheel-dir scratch/wheel-dist`, install it into a clean target, and run `python tests/wheel_smoke.py <target-directory>`. The smoke test imports the installed copy and runs native inference with a working directory outside the checkout.

The regression suite tests invalid posture, rapid reps after rest, unilateral lunges, occlusion, different source frame rates, camera cleanup/finalization, OAuth isolation, atomic persistence, upload worker termination, yoga results and nutrition invariants. These are software behavior checks. They do not establish population-wide pose accuracy. The historical `TESTING_REPORT.md` is a dated record, not a current acceptance certificate.

## Optional ML

```sh
pip install --require-hashes -r requirements-ml.txt
python -m core.ml.train_model
```

Training requires at least 20 independently reviewed rows, both `good_rep`/`bad_rep` expert classes, and at least five participants. Supply `expert_label`, `label_source=expert`, and pseudonymous `participant_id`, along with the feature columns. Rule/model labels are rejected as training targets. Participant-disjoint evaluation reports bad-form classification metrics. An acceptable real-world validation set still has to be collected with consent and expert review; none is fabricated here.

Model inference is opt-in (`SMARTTRAINER_ENABLE_ML=1`) and accepts only compatible expert-provenance artifacts loaded through conservative `skops` type checks. A model cannot override mandatory quality gates. Rule-only inference imports no training libraries.

## Updating dependencies

Direct inputs are `requirements.in`, `requirements-dev.in`, and `requirements-ml.in`. Regenerate all lockfiles together with `uv pip compile --python-version 3.11 --universal --generate-hashes --output-file <matching .txt> <input .in>`, then verify cold installation, native imports, unit/integration tests, and an unsuppressed audit. Metadata consistency alone does not establish native ABI compatibility.

## License

MIT. The bundled pose model is Apache 2.0; source/version information is in `core/resources/README.md`.
