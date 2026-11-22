-- 4. Table privileges for logged-in staff. New Supabase projects do not grant
-- table access to the API roles automatically; row-level security policies
-- (migration 2) still decide which rows each user may touch.

grant select                         on public.app_config           to authenticated;
grant select, insert, update, delete on public.students             to authenticated;
grant select, insert, update, delete on public.courses              to authenticated;
grant select, insert, delete         on public.course_registrations to authenticated;
grant select, insert, update, delete on public.attendance_sessions  to authenticated;
grant select, update, delete         on public.attendance           to authenticated;
grant select, insert, update         on public.enroll_jobs          to authenticated;

-- Server-side tools (service role) get full access; it bypasses RLS anyway.
grant all on all tables in schema public to service_role;
