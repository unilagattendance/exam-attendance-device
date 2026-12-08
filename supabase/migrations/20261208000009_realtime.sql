-- 9. Realtime: the web app is told the moment the device reports a scan or
--    finishes a command, instead of asking every 1-2 seconds.
--    Only these two small tables are published. devices is NOT published:
--    the device updates it every second, which would use up the free plan's
--    Realtime message quota; the app still reads device status every few seconds.
--    Row level security applies: only staff receive these changes.
alter publication supabase_realtime add table public.device_events, public.device_commands;

-- The device can send its new state with a command's result, so the app
-- shows the result and the updated controls at the same moment.
drop function public.device_ack_command(text, uuid, boolean, text);
create function public.device_ack_command(p_token text, p_command_id uuid, p_ok boolean,
                                          p_result text default null,
                                          p_state jsonb default null) returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
begin
  if p_state is not null then
    update public.devices set state = p_state where id = v_dev;
  end if;
  update public.device_commands
     set status = case when p_ok then 'done' else 'failed' end,
         result = left(p_result, 500)
   where id = p_command_id and device_id = v_dev and status in ('pending', 'sent');
end $$;
revoke all on function public.device_ack_command(text, uuid, boolean, text, jsonb) from public, authenticated;
grant execute on function public.device_ack_command(text, uuid, boolean, text, jsonb) to anon;
