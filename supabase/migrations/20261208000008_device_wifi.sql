-- 8. Wi-Fi networks managed from the web app.
--    Staff add or remove the networks a device may use (e.g. the hotspot at a
--    venue). Passwords can be written but never read back through the app;
--    only the device itself fetches them, with its token.

create table public.device_wifi (
  id         uuid primary key default gen_random_uuid(),
  device_id  uuid not null references public.devices (id) on delete cascade,
  ssid       text not null check (char_length(ssid) between 1 and 32),
  password   text not null default '' check (password = '' or char_length(password) between 8 and 63),
  created_by uuid default auth.uid() references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  unique (device_id, ssid)
);
create index device_wifi_created_by_idx on public.device_wifi (created_by);

alter table public.device_wifi enable row level security;
revoke all on public.device_wifi from anon, authenticated;
grant select (id, device_id, ssid, created_by, created_at), insert (device_id, ssid, password), delete
  on public.device_wifi to authenticated;
grant all on public.device_wifi to service_role;

create policy "staff see device networks" on public.device_wifi
  for select to authenticated using ((select public.is_staff()));
create policy "staff add device networks" on public.device_wifi
  for insert to authenticated with check ((select public.is_staff()));
create policy "staff remove device networks" on public.device_wifi
  for delete to authenticated using ((select public.is_staff()));

-- A fingerprint of the device's network list, so the device can tell when it changed.
create function public._wifi_rev(p_device uuid) returns text
language sql stable security definer set search_path = '' as $$
  select coalesce(md5(string_agg(id::text || ssid || password, ',' order by id)), 'none')
  from public.device_wifi where device_id = p_device
$$;
revoke all on function public._wifi_rev(uuid) from public, anon, authenticated;

-- device_poll now also returns wifi_rev.
create or replace function public.device_poll(p_token text, p_state jsonb default null) returns jsonb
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
    'wifi_rev', public._wifi_rev(v_dev),
    'server_time', to_char(now() at time zone public._tz(), 'YYYY-MM-DD HH24:MI:SS'));
end $$;

-- The device fetches its networks (newest first) when wifi_rev changes.
create function public.device_get_wifi(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
begin
  return jsonb_build_object(
    'rev', public._wifi_rev(v_dev),
    'networks', coalesce((select jsonb_agg(jsonb_build_object('ssid', ssid, 'password', password)
                                           order by created_at desc)
                          from public.device_wifi where device_id = v_dev), '[]'::jsonb));
end $$;

revoke all on function public.device_poll(text, jsonb), public.device_get_wifi(text) from public, authenticated;
grant execute on function public.device_poll(text, jsonb), public.device_get_wifi(text) to anon;
