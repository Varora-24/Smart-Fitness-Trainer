# Supabase schema, authorization, and authentication setup

The migration defines the complete application schema, ownership policies, atomic
workout persistence, upload permits, and personal-data export/deletion. Application
code never creates tables or changes policies. No migration is applied to a hosted
project automatically.

## Local verification

Install the Supabase CLI and Docker, then run from the repository root:

```sh
supabase start
supabase db reset
supabase test db
```

The pgTAP suite exercises anonymous access, two-user profile/session/rep isolation,
write ownership, atomic batch rollback, idempotency, quota permissions, export, and
data deletion. `db reset` is destructive to the LOCAL development database only.
Never point test tooling at a production project.

The optional Python HTTP suite additionally submits ten simultaneous quota requests
and requires exactly five permits. The test refuses non-local URLs. Get the local
anonymous key from `supabase status` and pass it through the environment:

```sh
SUPABASE_INTEGRATION=1 SUPABASE_TEST_ANON_KEY='<local anonymous key>' pytest tests/integration -q
```

PowerShell equivalent:

```powershell
$env:SUPABASE_INTEGRATION = '1'
$env:SUPABASE_TEST_ANON_KEY = '<local anonymous key>'
pytest tests/integration -q
```

Test users persist only in the local stack until the next local reset. No service
role key is required. In local `config.toml`, email confirmation is disabled for
tests; enable email confirmation and configure delivery in a hosted deployment.

## Existing deployment migration

Review and back up the target schema and data before applying the checked-in
migration through your normal deployment process. The migration assumes existing
`profiles`, `sessions`, `reps`, and `upload_logs` use the column names/types described
in its CREATE TABLE statements. A materially different schema needs an explicit
conversion migration first; do not delete existing tables to make this one pass.

Existing rows are preserved; completed historical rep sessions are marked finalized.
New columns are added with defaults. Ownership policies on the four app tables are
REPLACED, because permissive Postgres policies combine with OR. Legacy invalid rows
are left intact, and named NOT VALID metric checks enforce constraints on new and
updated rows. Backfill and validate legacy constraints after reviewing old data.
Existing duplicate `(user_id, client_workout_id)` or `(session_id, rep_index)` values
must be reconciled before the new uniqueness indexes can be created.
Rep symmetry is nullable: a unilateral/occluded view is not a measured zero. The
migration removes the legacy NOT NULL/default from that column; other score
constraints remain enforced.

The Supabase anonymous/publishable key belongs in the web app. Never substitute a
service role/secret key; privileged keys can bypass RLS. The database also verifies
`auth.uid()` in RPCs; Python verifies the actual access-token user and filters reads
by that identity. Do not use application read filters as a substitute for RLS.

`reserve_upload()` takes NO caller-supplied owner or limit. It uses `auth.uid()`,
an owner-scoped transaction advisory lock, and a fixed five-per-hour cap; direct
quota inserts/deletes are denied. `save_workout()` uses the same pattern with a
user/workout lock and writes aggregate + rep rows in one transaction. Retain a
stable UUID for retries; an already committed UUID returns its original session
without mutating or duplicating it.

## Google sign-in

Configure `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `OAUTH_REDIRECT_URL` in the app's
runtime secrets. Set the redirect to the deployed Streamlit root URL (HTTPS, or
HTTP localhost for local development), and allow this URL with its `login_tx`
query parameter in Supabase Auth's redirect allow list. Enable the Google provider
in Supabase and configure its provider credentials there, not in the app source.

The user selects **Prepare Google sign-in**, then opens the supplied Google link
in a NEW tab. Keep the original app tab open. The original tab holds a separate
random handoff secret only in its Streamlit server session. A bounded process-local
registry holds its PKCE client. The callback tab exchanges the code with the
original client's PKCE storage and deposits the result; it NEVER logs itself in.
Only the original tab can consume the result using its private secret. Transactions
expire after five minutes and are one-use. Verifiers never appear in a URL or a
public database table. Legacy `verifier` and `vid` callback links are rejected.

This handoff requires the callback and original tab to reach the SAME Python
process. Use a single app process or sticky routing. Server restart, process
mismatch, tab closure, expired/reused transaction, or failed exchange fails closed;
email sign-in remains available. This is intentional; do not restore a public
verifier lookup to work around routing. Login/logout clears prior users' private
session data. The legacy `oauth_states` table and verifier RPC are not dropped,
but public/anonymous/authenticated access is revoked for every function overload.

## Personal data and retention

History displays only the current user's saved database records; shared local
`last_session.json` files are never read by the web app. **Your Data** exports all
owned database profile, sessions, reps and upload logs as JSON, without page-size
truncation. **Delete my saved data** removes owned profile, workout and rep records
atomically; it does not delete the Supabase Auth login account. The UI explains
this distinction and directs account-deletion requests to the deployment owner.

Upload timestamp/owner records remain so data deletion cannot reset the hourly
abuse quota. Records older than one hour no longer count and are deleted on that
user's next reservation. For idle users, configure a privileged scheduled cleanup
so expired upload logs do not accumulate, for example an hourly database job:

```sql
DELETE FROM public.upload_logs WHERE created_at <= now() - interval '1 hour';
```

Publish the actual cleanup/backup retention policy of your deployment. Never grant
this maintenance DELETE privilege to web users. Account deletion should be handled
through an authenticated administrative process; fresh-schema foreign keys cascade
owned records when the corresponding `auth.users` account is removed. Avoid copying
production data into development environments or container images.
