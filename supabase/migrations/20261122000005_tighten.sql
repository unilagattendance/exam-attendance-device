-- 5. Tightening after the Supabase advisor review.
-- The device_* functions are intentionally callable with the publishable
-- (anon) key, because each one checks the device token itself. Staff
-- accounts never need them, so remove that access.
revoke execute on function
  public.device_hello(text),
  public.device_list_sessions(text),
  public.device_get_session(text, uuid),
  public.device_get_templates(text, uuid, int, int),
  public.device_upload_attendance(text, uuid, jsonb),
  public.device_next_enroll_job(text),
  public.device_finish_enroll_job(text, uuid, text, text)
from authenticated;

-- The trigger helper is never called directly.
revoke all on function public.touch_updated_at() from public, anon, authenticated;

create index students_created_by_idx on public.students (created_by);
create index attendance_sessions_created_by_idx on public.attendance_sessions (created_by);
create index enroll_jobs_created_by_idx on public.enroll_jobs (created_by);
