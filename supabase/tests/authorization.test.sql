-- Run with `supabase test db` after `supabase db reset` on LOCAL Supabase.
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

insert into auth.users(id,email) values
 ('10000000-0000-0000-0000-000000000001','audit-a@example.invalid'),
 ('20000000-0000-0000-0000-000000000002','audit-b@example.invalid');

set local role authenticated;
select set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',true);
select lives_ok($$insert into public.profiles(id,display_name) values
 ('10000000-0000-0000-0000-000000000001','A')$$,'owner can insert profile');
select throws_ok($$insert into public.profiles(id,display_name) values
 ('20000000-0000-0000-0000-000000000002','fake B')$$,'42501',null,'cannot insert another profile');
select lives_ok($$select public.save_workout('30000000-0000-0000-0000-000000000003','curls',
 '{"total_reps":1,"clean_reps":1,"bad_reps":0,"duration_secs":3,"avg_rep_score":90}'::jsonb,
 '[{"exercise":"curls","rep_score":90,"rep_label":"good_rep"}]'::jsonb)$$,'atomic save succeeds');
select set_config('test.owner_session_id',(select id::text from public.sessions limit 1),true);
select lives_ok($$select public.save_workout('30000000-0000-0000-0000-000000000003','curls',
 '{"total_reps":1,"clean_reps":1,"bad_reps":0}'::jsonb,
 '[{"rep_label":"good_rep"}]'::jsonb)$$,'same workout can be safely retried');
select is((select count(*) from public.sessions),1::bigint,'retry does not duplicate sessions');
select is((select count(*) from public.reps),1::bigint,'retry does not duplicate reps');
select ok((select symmetry is null from public.reps limit 1),
 'unmeasured symmetry remains NULL instead of a fabricated zero');
select throws_ok($$select public.save_workout('40000000-0000-0000-0000-000000000004','curls',
 '{"total_reps":1,"clean_reps":1,"bad_reps":0}'::jsonb,
 '[{"rep_label":"invalid"}]'::jsonb)$$,'P0001',null,'invalid rep rejects whole transaction');
select is((select count(*) from public.sessions),1::bigint,'failed batch leaves no aggregate row');
select throws_ok($$update public.sessions set user_id='20000000-0000-0000-0000-000000000002'$$,
 '42501',null,'cannot transfer a session to another owner');

select set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',true);
select is((select count(*) from public.sessions),0::bigint,'B cannot see A sessions');
select is((select count(*) from public.reps),0::bigint,'B cannot see A reps');
select is((select count(*) from public.profiles),0::bigint,'B cannot see A profile');
with changed as (update public.sessions set calories=999 returning id)
select is((select count(*) from changed),0::bigint,'B cannot update A sessions');
with changed as (delete from public.reps returning id)
select is((select count(*) from changed),0::bigint,'B cannot delete A reps');
select throws_ok($$insert into public.sessions(user_id,exercise)
 values('10000000-0000-0000-0000-000000000001','fake')$$,
 '42501',null,'B cannot insert A sessions');
select throws_ok($$insert into public.reps(session_id,exercise,rep_label)
 values(current_setting('test.owner_session_id')::bigint,'fake','good_rep')$$,
 '42501',null,'B cannot insert a rep into A session');
select lives_ok($$insert into public.profiles(id,display_name)
 values('20000000-0000-0000-0000-000000000002','B')$$,'B can create own profile');
select lives_ok($$select public.save_workout('50000000-0000-0000-0000-000000000005','tree_pose',
 '{"workout_type":"yoga","hold_secs":12,"avg_alignment":90}'::jsonb,'[]'::jsonb)$$,
 'B can save a yoga hold');
select is(jsonb_array_length(public.export_my_data()->'sessions'),1,'export contains only own session');
select is((public.export_my_data()->'profile'->>'display_name'),'B','export contains only own profile');
select ok(public.reserve_upload(),'quota permit 1');
select ok(public.reserve_upload(),'quota permit 2');
select ok(public.reserve_upload(),'quota permit 3');
select ok(public.reserve_upload(),'quota permit 4');
select ok(public.reserve_upload(),'quota permit 5');
select ok(not public.reserve_upload(),'sixth upload is rejected');
select throws_ok($$insert into public.upload_logs(user_id)
 values('20000000-0000-0000-0000-000000000002')$$,
 '42501',null,'direct quota writes are forbidden');
select throws_ok($$delete from public.upload_logs$$,'42501',null,'quota records cannot be deleted by user');
select ok(public.delete_my_data(),'owned data deletion succeeds');
select is((select count(*) from public.sessions),0::bigint,'own sessions deleted');
select is((select count(*) from public.reps),0::bigint,'own reps deleted');
select is((select count(*) from public.profiles),0::bigint,'own profile deleted');
select ok(not public.reserve_upload(),'deleting health data cannot reset quota');

select set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',true);
select is((select count(*) from public.sessions),1::bigint,'A session survives B deletion');
select is((select count(*) from public.reps),1::bigint,'A reps survive B deletion');
select is((select count(*) from public.profiles),1::bigint,'A profile survives B deletion');

set local role anon;
select set_config('request.jwt.claim.sub','',true);
select throws_ok($$select * from public.sessions$$,'42501',null,'anonymous session reads forbidden');
select throws_ok($$select public.reserve_upload()$$,'42501',null,'anonymous quota RPC forbidden');
select throws_ok($$select public.export_my_data()$$,'42501',null,'anonymous export forbidden');
select throws_ok($$select public.delete_my_data()$$,'42501',null,'anonymous deletion forbidden');
select * from finish();
rollback;
