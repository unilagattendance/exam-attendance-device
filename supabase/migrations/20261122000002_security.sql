-- 2. Roles, row-level security, column privileges and photo storage.
--
-- New sign-ups get role 'pending' and can see nothing until an admin
-- promotes them. Fingerprint templates and device token hashes are never
-- readable from the apps; devices use the functions in migration 3.

-- ---- role helpers ----------------------------------------------------------
create function public.app_role() returns text
language sql stable security definer set search_path = '' as $$
  select role from public.profiles where id = (select auth.uid())
$$;

create function public.is_staff() returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce(public.app_role() in ('invigilator', 'admin'), false)
$$;

create function public.is_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce(public.app_role() = 'admin', false)
$$;

revoke all on function public.app_role(), public.is_staff(), public.is_admin() from public, anon;
grant execute on function public.app_role(), public.is_staff(), public.is_admin() to authenticated;

-- Profile row for every new Auth user (role 'pending').
create function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, full_name)
  values (new.id, new.raw_user_meta_data ->> 'full_name');
  return new;
end $$;
revoke all on function public.handle_new_user() from public, anon, authenticated;

create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- Admins change roles through this function (users cannot edit their own role).
create function public.admin_set_role(p_user uuid, p_role text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then
    raise exception 'admins only' using errcode = '42501';
  end if;
  if p_role not in ('pending', 'invigilator', 'admin') then
    raise exception 'invalid role %', p_role;
  end if;
  update public.profiles set role = p_role where id = p_user;
end $$;
revoke all on function public.admin_set_role(uuid, text) from public, anon;
grant execute on function public.admin_set_role(uuid, text) to authenticated;

-- ---- table privileges ------------------------------------------------------
alter table public.app_config           enable row level security;
alter table public.profiles             enable row level security;
alter table public.students             enable row level security;
alter table public.fingerprints         enable row level security;
alter table public.courses              enable row level security;
alter table public.course_registrations enable row level security;
alter table public.devices              enable row level security;
alter table public.attendance_sessions  enable row level security;
alter table public.attendance           enable row level security;
alter table public.enroll_jobs          enable row level security;

-- Nothing is readable without logging in.
revoke all on all tables in schema public from anon;

-- Column-level limits: hide templates, token hashes and the role column.
revoke all on public.fingerprints, public.devices, public.profiles from authenticated;
grant select (id, student_id, finger, created_at), delete on public.fingerprints to authenticated;
grant select (id, name, active, last_seen_at, created_at), update (name, active), delete
  on public.devices to authenticated;
grant select, update (full_name) on public.profiles to authenticated;

-- ---- policies ----------------------------------------------------------------
create policy "staff read config" on public.app_config
  for select to authenticated using ((select public.is_staff()));

create policy "read own profile, admins read all" on public.profiles
  for select to authenticated
  using (id = (select auth.uid()) or (select public.is_admin()));
create policy "edit own name" on public.profiles
  for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

create policy "staff read students" on public.students
  for select to authenticated using ((select public.is_staff()));
create policy "staff add students" on public.students
  for insert to authenticated with check ((select public.is_staff()));
create policy "staff edit students" on public.students
  for update to authenticated
  using ((select public.is_staff())) with check ((select public.is_staff()));
create policy "admins delete students" on public.students
  for delete to authenticated using ((select public.is_admin()));

create policy "staff see enrolled fingers" on public.fingerprints
  for select to authenticated using ((select public.is_staff()));
create policy "admins delete fingerprints" on public.fingerprints
  for delete to authenticated using ((select public.is_admin()));

create policy "staff read courses" on public.courses
  for select to authenticated using ((select public.is_staff()));
create policy "admins add courses" on public.courses
  for insert to authenticated with check ((select public.is_admin()));
create policy "admins edit courses" on public.courses
  for update to authenticated
  using ((select public.is_admin())) with check ((select public.is_admin()));
create policy "admins delete courses" on public.courses
  for delete to authenticated using ((select public.is_admin()));

create policy "staff read registrations" on public.course_registrations
  for select to authenticated using ((select public.is_staff()));
create policy "staff add registrations" on public.course_registrations
  for insert to authenticated with check ((select public.is_staff()));
create policy "staff remove registrations" on public.course_registrations
  for delete to authenticated using ((select public.is_staff()));

create policy "staff read devices" on public.devices
  for select to authenticated using ((select public.is_staff()));
create policy "admins edit devices" on public.devices
  for update to authenticated
  using ((select public.is_admin())) with check ((select public.is_admin()));
create policy "admins delete devices" on public.devices
  for delete to authenticated using ((select public.is_admin()));

create policy "staff read sessions" on public.attendance_sessions
  for select to authenticated using ((select public.is_staff()));
create policy "staff add sessions" on public.attendance_sessions
  for insert to authenticated with check ((select public.is_staff()));
create policy "staff edit sessions" on public.attendance_sessions
  for update to authenticated
  using ((select public.is_staff())) with check ((select public.is_staff()));
create policy "admins delete sessions" on public.attendance_sessions
  for delete to authenticated using ((select public.is_admin()));

create policy "staff read attendance" on public.attendance
  for select to authenticated using ((select public.is_staff()));
create policy "admins correct attendance" on public.attendance
  for update to authenticated
  using ((select public.is_admin())) with check ((select public.is_admin()));
create policy "admins delete attendance" on public.attendance
  for delete to authenticated using ((select public.is_admin()));

create policy "staff read enroll jobs" on public.enroll_jobs
  for select to authenticated using ((select public.is_staff()));
create policy "staff create enroll jobs" on public.enroll_jobs
  for insert to authenticated
  with check ((select public.is_staff()) and status = 'pending');
create policy "staff cancel enroll jobs" on public.enroll_jobs
  for update to authenticated
  using ((select public.is_staff())) with check (status = 'cancelled');

-- ---- report view (respects the caller's permissions) ------------------------
create view public.session_attendance with (security_invoker = true) as
select se.id          as session_id,
       c.code         as course_code,
       c.title        as course_title,
       se.kind,
       se.venue,
       se.starts_at,
       st.id          as student_id,
       st.matric_no,
       st.surname,
       st.other_names,
       st.photo_path,
       a.signed_in_at,
       a.signed_out_at,
       a.signin_late,
       a.signout_early,
       case when a.id is null then 'absent'
            when a.signed_out_at is null then 'signed_in'
            else 'signed_out' end as status
from public.attendance_sessions se
join public.courses c               on c.id = se.course_id
join public.course_registrations r  on r.course_id = se.course_id
join public.students st             on st.id = r.student_id
left join public.attendance a       on a.session_id = se.id and a.student_id = st.id;

revoke all on public.session_attendance from anon;
grant select on public.session_attendance to authenticated;

-- ---- student photos (private bucket, max 2 MB) --------------------------------
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('student-photos', 'student-photos', false, 2097152,
        array['image/jpeg', 'image/png', 'image/webp']);

create policy "staff read student photos" on storage.objects
  for select to authenticated
  using (bucket_id = 'student-photos' and (select public.is_staff()));
create policy "staff upload student photos" on storage.objects
  for insert to authenticated
  with check (bucket_id = 'student-photos' and (select public.is_staff()));
create policy "staff replace student photos" on storage.objects
  for update to authenticated
  using (bucket_id = 'student-photos' and (select public.is_staff()))
  with check (bucket_id = 'student-photos' and (select public.is_staff()));
create policy "admins delete student photos" on storage.objects
  for delete to authenticated
  using (bucket_id = 'student-photos' and (select public.is_admin()));
