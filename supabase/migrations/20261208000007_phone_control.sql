-- 7. Phone-only control: the device has no screen or buttons.
--    * device_commands: the web app tells a device what to do
--      (start/stop a session, allow late sign-in, allow one early sign-out,
--      end the session, upload now).
--    * device_events: the device reports what used to appear on its screen
--      (each scan's result, enrollment steps, download progress), so the
--      web app can show it live.
--    * devices.state: the device's own report of what it is doing.

alter table public.devices add column state jsonb not null default '{}'::jsonb;
grant select (state) on public.devices to authenticated;

create table public.device_commands (
  id         uuid primary key default gen_random_uuid(),
  device_id  uuid not null references public.devices (id) on delete cascade,
  command    text not null check (command in (
               'start_session', 'stop', 'allow_late', 'block_late',
               'allow_early_out', 'end_session', 'sync')),
  session_id uuid references public.attendance_sessions (id) on delete cascade,
  status     text not null default 'pending'
             check (status in ('pending', 'sent', 'done', 'failed', 'cancelled')),
  result     text,
  created_by uuid default auth.uid() references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index device_commands_queue_idx on public.device_commands (device_id, status, created_at);
create index device_commands_session_idx on public.device_commands (session_id);
create index device_commands_created_by_idx on public.device_commands (created_by);
create trigger device_commands_touch before update on public.device_commands
  for each row execute function public.touch_updated_at();

create table public.device_events (
  id          bigint generated always as identity primary key,
  device_id   uuid not null references public.devices (id) on delete cascade,
  session_id  uuid references public.attendance_sessions (id) on delete cascade,
  job_id      uuid references public.enroll_jobs (id) on delete cascade,
  kind        text not null,          -- e.g. in, out, late, not_recognised, enroll_step, info
  matric      text,
  title       text,                   -- e.g. 'SIGNED IN 08:57'
  detail      text,                   -- e.g. 'Wait 12 min'
  device_time text,                   -- local time on the device when it happened
  created_at  timestamptz not null default now()
);
create index device_events_device_idx on public.device_events (device_id, id desc);
create index device_events_session_idx on public.device_events (session_id, id desc);
create index device_events_job_idx on public.device_events (job_id);

alter table public.device_commands enable row level security;
alter table public.device_events enable row level security;
revoke all on public.device_commands, public.device_events from anon;
grant select, insert, update on public.device_commands to authenticated;
grant select on public.device_events to authenticated;
grant all on public.device_commands, public.device_events to service_role;

create policy "staff read device commands" on public.device_commands
  for select to authenticated using ((select public.is_staff()));
create policy "staff send device commands" on public.device_commands
  for insert to authenticated
  with check ((select public.is_staff()) and status = 'pending');
create policy "staff cancel device commands" on public.device_commands
  for update to authenticated
  using ((select public.is_staff())) with check (status = 'cancelled');
create policy "staff read device events" on public.device_events
  for select to authenticated using ((select public.is_staff()));

-- ---- device side ------------------------------------------------------------
-- Called every few seconds. Saves the device's state, expires stale commands
-- (so a device switched on tomorrow does not act on today's buttons), and
-- hands over new commands, oldest first.
create function public.device_poll(p_token text, p_state jsonb default null) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  v_cmds jsonb;
begin
  if p_state is not null then
    update public.devices set state = p_state where id = v_dev;
  end if;
  update public.device_commands set status = 'failed', result = 'expired (device was offline)'
   where device_id = v_dev and status = 'pending' and created_at < now() - interval '10 minutes';
  with c as (
    update public.device_commands set status = 'sent'
     where device_id = v_dev and status = 'pending'
     returning id, command, session_id, created_at
  )
  select coalesce(jsonb_agg(jsonb_build_object('id', id, 'command', command, 'session_id', session_id)
                            order by created_at), '[]'::jsonb)
    into v_cmds from c;
  return jsonb_build_object(
    'commands', v_cmds,
    'enroll_pending', exists (select 1 from public.enroll_jobs
                              where device_id = v_dev and status = 'pending'),
    'server_time', to_char(now() at time zone public._tz(), 'YYYY-MM-DD HH24:MI:SS'));
end $$;

create function public.device_ack_command(p_token text, p_command_id uuid, p_ok boolean,
                                          p_result text default null) returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
begin
  update public.device_commands
     set status = case when p_ok then 'done' else 'failed' end,
         result = left(p_result, 500)
   where id = p_command_id and device_id = v_dev and status in ('pending', 'sent');
end $$;

-- p_events: [{"kind","matric","title","detail","session_id","job_id","device_time"}, ...]
create function public.device_report_events(p_token text, p_events jsonb) returns int
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  e jsonb;
  n int := 0;
  v_session uuid;
  v_job uuid;
begin
  for e in select * from jsonb_array_elements(coalesce(p_events, '[]'::jsonb)) limit 50 loop
    v_session := null;
    v_job := null;
    begin
      v_session := nullif(e ->> 'session_id', '')::uuid;
    exception when others then v_session := null;
    end;
    begin
      v_job := nullif(e ->> 'job_id', '')::uuid;
    exception when others then v_job := null;
    end;
    if v_session is not null and not exists (select 1 from public.attendance_sessions where id = v_session) then
      v_session := null;
    end if;
    if v_job is not null and not exists (select 1 from public.enroll_jobs where id = v_job and device_id = v_dev) then
      v_job := null;
    end if;
    insert into public.device_events (device_id, session_id, job_id, kind, matric, title, detail, device_time)
    values (v_dev, v_session, v_job, left(coalesce(e ->> 'kind', 'info'), 40), left(e ->> 'matric', 40),
            left(e ->> 'title', 80), left(e ->> 'detail', 200), left(e ->> 'device_time', 20));
    n := n + 1;
  end loop;
  return n;
end $$;

revoke all on function
  public.device_poll(text, jsonb),
  public.device_ack_command(text, uuid, boolean, text),
  public.device_report_events(text, jsonb)
from public, authenticated;
grant execute on function
  public.device_poll(text, jsonb),
  public.device_ack_command(text, uuid, boolean, text),
  public.device_report_events(text, jsonb)
to anon;
