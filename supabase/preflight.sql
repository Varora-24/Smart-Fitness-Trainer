-- READ-ONLY deployment preflight. Run as the migration administrator before
-- applying 202612070001. Output is schema/authorization metadata and counts;
-- it contains no credentials or individual users' workout/profile values.
begin transaction read only;

select current_database() as database_name, current_user as migration_role,
  version() as postgres_version;

select table_name, column_name, data_type, udt_name, is_nullable, column_default
from information_schema.columns
where table_schema = 'public'
  and table_name in ('profiles','sessions','reps','upload_logs')
order by table_name, ordinal_position;

select c.relname as table_name, c.relrowsecurity as row_security,
  c.relforcerowsecurity as force_row_security,
  pg_get_userbyid(c.relowner) as owner
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public' and c.relname in ('profiles','sessions','reps','upload_logs');

select tablename, policyname, roles, cmd, qual, with_check
from pg_policies where schemaname = 'public'
  and tablename in ('profiles','sessions','reps','upload_logs')
order by tablename, policyname;

select grantee, table_name, privilege_type
from information_schema.role_table_grants
where table_schema = 'public'
  and table_name in ('profiles','sessions','reps','upload_logs','oauth_states')
order by table_name, grantee, privilege_type;

select p.oid::regprocedure as function_signature, p.prosecdef as security_definer,
  pg_get_userbyid(p.proowner) as owner, p.proacl
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname in ('save_workout','reserve_upload','export_my_data','delete_my_data',
                   'consume_oauth_verifier');

-- Look for migration prerequisites such as different primary-key types and
-- missing foreign keys. Do not modify existing data to make checks pass blindly.
select c.relname as table_name, con.conname, con.contype, con.convalidated,
  pg_get_constraintdef(con.oid) as definition
from pg_constraint con join pg_class c on c.oid = con.conrelid
join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public' and c.relname in ('profiles','sessions','reps','upload_logs')
order by c.relname, con.conname;

rollback;
