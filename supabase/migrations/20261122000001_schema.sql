-- 1. Tables for the fingerprint attendance system.
-- Times are stored as timestamptz (UTC); app_config.timezone converts them
-- to the device's local date/time.

create table public.app_config (
  key   text primary key,
  value text not null
);
insert into public.app_config (key, value) values ('timezone', 'Africa/Lagos');

-- Staff accounts (admins and invigilators). One row per Supabase Auth user.
create table public.profiles (
  id         uuid primary key references auth.users (id) on delete cascade,
  full_name  text,
  role       text not null default 'pending'
             check (role in ('pending', 'invigilator', 'admin')),
  created_at timestamptz not null default now()
);

create table public.students (
  id          uuid primary key default gen_random_uuid(),
  matric_no   text not null unique
              check (matric_no = upper(btrim(matric_no)) and matric_no <> ''),
  surname     text not null check (btrim(surname) <> ''),
  other_names text not null check (btrim(other_names) <> ''),
  department  text,
  level       int check (level between 100 and 900),
  email       text,
  phone       text,
  photo_path  text,                 -- object path in the student-photos bucket
  consent_at  timestamptz,          -- when the student agreed to biometric capture
  created_by  uuid default auth.uid() references auth.users (id) on delete set null,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

-- AS608 templates: 512 bytes each, never fingerprint images.
create table public.fingerprints (
  id         uuid primary key default gen_random_uuid(),
  student_id uuid not null references public.students (id) on delete cascade,
  finger     text not null check (finger in (
               'right_thumb', 'left_thumb', 'right_index', 'left_index',
               'right_middle', 'left_middle', 'right_ring', 'left_ring',
               'right_little', 'left_little')),
  template   bytea not null check (octet_length(template) = 512),
  created_at timestamptz not null default now(),
  unique (student_id, finger)
);

create table public.courses (
  id         uuid primary key default gen_random_uuid(),
  code       text not null unique check (code = upper(btrim(code)) and code <> ''),
  title      text not null,
  department text,
  level      int check (level between 100 and 900),
  created_at timestamptz not null default now()
);

create table public.course_registrations (
  course_id  uuid not null references public.courses (id) on delete cascade,
  student_id uuid not null references public.students (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (course_id, student_id)
);
create index course_registrations_student_idx on public.course_registrations (student_id);

-- Each attendance device has a secret token; only its SHA-256 hash is stored.
create table public.devices (
  id           uuid primary key default gen_random_uuid(),
  name         text not null unique,
  token_hash   text not null unique,
  active       boolean not null default true,
  last_seen_at timestamptz,
  created_at   timestamptz not null default now()
);

create table public.attendance_sessions (
  id           uuid primary key default gen_random_uuid(),
  course_id    uuid not null references public.courses (id) on delete restrict,
  kind         text not null default 'exam' check (kind in ('exam', 'lecture')),
  title        text,
  venue        text,
  starts_at    timestamptz not null,
  duration_min int not null default 180 check (duration_min between 1 and 1440),
  device_id    uuid references public.devices (id) on delete set null,  -- null = any device
  status       text not null default 'scheduled' check (status in ('scheduled', 'closed')),
  created_by   uuid default auth.uid() references auth.users (id) on delete set null,
  created_at   timestamptz not null default now()
);
create index attendance_sessions_starts_idx on public.attendance_sessions (starts_at);
create index attendance_sessions_course_idx on public.attendance_sessions (course_id);
create index attendance_sessions_device_idx on public.attendance_sessions (device_id);

create table public.attendance (
  id            uuid primary key default gen_random_uuid(),
  session_id    uuid not null references public.attendance_sessions (id) on delete cascade,
  student_id    uuid not null references public.students (id) on delete cascade,
  signed_in_at  timestamptz not null,
  signed_out_at timestamptz,
  signin_late   boolean not null default false,   -- allowed in after the cut-off
  signout_early boolean not null default false,   -- allowed out before the minimum time
  signin_score  int,
  signout_score int,
  device_id     uuid references public.devices (id) on delete set null,
  updated_at    timestamptz not null default now(),
  unique (session_id, student_id),
  check (signed_out_at is null or signed_out_at >= signed_in_at)
);
create index attendance_student_idx on public.attendance (student_id);
create index attendance_device_idx on public.attendance (device_id);

-- Phone app asks a device to capture a finger; the device picks the job up.
create table public.enroll_jobs (
  id         uuid primary key default gen_random_uuid(),
  device_id  uuid not null references public.devices (id) on delete cascade,
  student_id uuid not null references public.students (id) on delete cascade,
  finger     text not null check (finger in (
               'right_thumb', 'left_thumb', 'right_index', 'left_index',
               'right_middle', 'left_middle', 'right_ring', 'left_ring',
               'right_little', 'left_little')),
  status     text not null default 'pending'
             check (status in ('pending', 'in_progress', 'done', 'failed', 'cancelled')),
  error      text,
  created_by uuid default auth.uid() references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index enroll_jobs_queue_idx on public.enroll_jobs (device_id, status, created_at);
create index enroll_jobs_student_idx on public.enroll_jobs (student_id);

create function public.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

create trigger students_touch before update on public.students
  for each row execute function public.touch_updated_at();
create trigger enroll_jobs_touch before update on public.enroll_jobs
  for each row execute function public.touch_updated_at();
