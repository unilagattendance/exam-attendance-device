-- 3. Device API. The Pico calls these over HTTPS as
--    POST /rest/v1/rpc/<function>  with the project's publishable key and
--    its own device token in the body. Every call checks the token, so a
--    device can only read rosters/templates for its sessions and write
--    attendance and enrollment results.

create function public._device_id(p_token text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  v_id uuid;
begin
  select id into v_id from public.devices
  where token_hash = encode(extensions.digest(coalesce(p_token, ''), 'sha256'), 'hex')
    and active;
  if v_id is null then
    raise exception 'invalid or inactive device token' using errcode = '28000';
  end if;
  update public.devices set last_seen_at = now() where id = v_id;
  return v_id;
end $$;
revoke all on function public._device_id(text) from public, anon, authenticated;

create function public._tz() returns text
language sql stable security definer set search_path = '' as $$
  select coalesce((select value from public.app_config where key = 'timezone'), 'UTC')
$$;
revoke all on function public._tz() from public, anon, authenticated;

-- Returns the session row if this device may use it, else raises.
create function public._device_session(p_device uuid, p_session uuid)
returns public.attendance_sessions
language plpgsql stable security definer set search_path = '' as $$
declare
  v public.attendance_sessions;
begin
  select * into v from public.attendance_sessions where id = p_session;
  if v.id is null or (v.device_id is not null and v.device_id <> p_device) then
    raise exception 'session not found for this device' using errcode = 'P0002';
  end if;
  return v;
end $$;
revoke all on function public._device_session(uuid, uuid) from public, anon, authenticated;

-- ---- admin: register a device; returns its token ONCE -----------------------
create function public.admin_create_device(p_name text) returns text
language plpgsql security definer set search_path = '' as $$
declare
  v_token text;
begin
  if not public.is_admin() then
    raise exception 'admins only' using errcode = '42501';
  end if;
  v_token := encode(extensions.gen_random_bytes(24), 'hex');
  insert into public.devices (name, token_hash)
  values (btrim(p_name), encode(extensions.digest(v_token, 'sha256'), 'hex'));
  return v_token;
end $$;
revoke all on function public.admin_create_device(text) from public, anon;
grant execute on function public.admin_create_device(text) to authenticated;

-- ---- device: who am I? (also sets last_seen_at) ------------------------------
create function public.device_hello(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
begin
  return jsonb_build_object(
    'device_id', v_dev,
    'name', (select name from public.devices where id = v_dev),
    'server_time', to_char(now() at time zone public._tz(), 'YYYY-MM-DD HH24:MI:SS'),
    'timezone', public._tz());
end $$;

-- ---- device: sessions from yesterday to a week ahead -------------------------
create function public.device_list_sessions(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  v_tz text := public._tz();
begin
  return coalesce((
    select jsonb_agg(jsonb_build_object(
             'id', se.id,
             'course', c.code,
             'title', coalesce(se.title, c.title),
             'type', se.kind,
             'venue', coalesce(se.venue, ''),
             'date', to_char(se.starts_at at time zone v_tz, 'YYYY-MM-DD'),
             'start', to_char(se.starts_at at time zone v_tz, 'HH24:MI'),
             'duration_min', se.duration_min,
             'students', (select count(*) from public.course_registrations r
                          where r.course_id = se.course_id))
           order by se.starts_at)
    from public.attendance_sessions se
    join public.courses c on c.id = se.course_id
    where se.status = 'scheduled'
      and (se.device_id is null or se.device_id = v_dev)
      and se.starts_at between now() - interval '1 day' and now() + interval '7 days'
  ), '[]'::jsonb);
end $$;

-- ---- device: session details + roster (same shape as session.json) ----------
create function public.device_get_session(p_token text, p_session_id uuid) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  v_tz text := public._tz();
  se public.attendance_sessions := public._device_session(v_dev, p_session_id);
  c public.courses;
begin
  select * into c from public.courses where id = se.course_id;
  return jsonb_build_object(
    'session', jsonb_build_object(
      'id', se.id,
      'course', c.code,
      'title', coalesce(se.title, c.title),
      'type', se.kind,
      'venue', coalesce(se.venue, ''),
      'date', to_char(se.starts_at at time zone v_tz, 'YYYY-MM-DD'),
      'start', to_char(se.starts_at at time zone v_tz, 'HH24:MI'),
      'duration_min', se.duration_min),
    'students', coalesce((
      select jsonb_agg(jsonb_build_object(
               'matric', st.matric_no,
               'surname', st.surname,
               'other_names', st.other_names,
               'fingers', (select count(*) from public.fingerprints f
                           where f.student_id = st.id))
             order by st.matric_no)
      from public.course_registrations r
      join public.students st on st.id = r.student_id
      where r.course_id = se.course_id), '[]'::jsonb),
    'templates_total', (
      select count(*) from public.fingerprints f
      join public.course_registrations r on r.student_id = f.student_id
      where r.course_id = se.course_id));
end $$;

-- ---- device: templates, a page at a time (keeps Pico memory use small) ---------
create function public.device_get_templates(p_token text, p_session_id uuid,
                                            p_offset int default 0, p_limit int default 10)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  se public.attendance_sessions := public._device_session(v_dev, p_session_id);
begin
  return coalesce((
    select jsonb_agg(jsonb_build_object(
             'matric', t.matric_no,
             'finger', t.finger,
             'template', replace(encode(t.template, 'base64'), E'\n', ''))
           order by t.matric_no, t.finger)
    from (
      select st.matric_no, f.finger, f.template
      from public.fingerprints f
      join public.students st on st.id = f.student_id
      join public.course_registrations r on r.student_id = st.id
      where r.course_id = se.course_id
      order by st.matric_no, f.finger
      offset greatest(p_offset, 0) limit least(greatest(p_limit, 1), 50)
    ) t
  ), '[]'::jsonb);
end $$;

-- ---- device: upload attendance log lines (safe to send twice) --------------------
-- p_events: the device's att_*.jsonl lines as a JSON array, e.g.
--   [{"ev":"in","matric":"CSC/2019/045","ts":"2026-11-16 08:57:03","score":108,"late":false}, ...]
create function public.device_upload_attendance(p_token text, p_session_id uuid, p_events jsonb)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  v_tz text := public._tz();
  se public.attendance_sessions := public._device_session(v_dev, p_session_id);
  e jsonb;
  v_student uuid;
  v_ts timestamptz;
  v_ok int := 0;
  v_skipped int := 0;
begin
  for e in select * from jsonb_array_elements(coalesce(p_events, '[]'::jsonb)) loop
    if e ->> 'ev' = 'end' then
      update public.attendance_sessions set status = 'closed' where id = se.id;
      v_ok := v_ok + 1;
      continue;
    end if;

    select st.id into v_student
    from public.students st
    join public.course_registrations r on r.student_id = st.id and r.course_id = se.course_id
    where st.matric_no = e ->> 'matric';
    if v_student is null or e ->> 'ts' is null then
      v_skipped := v_skipped + 1;
      continue;
    end if;
    v_ts := (e ->> 'ts')::timestamp at time zone v_tz;

    if e ->> 'ev' = 'in' then
      insert into public.attendance as a
        (session_id, student_id, signed_in_at, signin_late, signin_score, device_id)
      values (se.id, v_student, v_ts, coalesce((e ->> 'late')::boolean, false),
              (e ->> 'score')::int, v_dev)
      on conflict (session_id, student_id) do update
        set signed_in_at = least(a.signed_in_at, excluded.signed_in_at),
            updated_at = now();
      v_ok := v_ok + 1;
    elsif e ->> 'ev' = 'out' then
      update public.attendance
         set signed_out_at = greatest(v_ts, signed_in_at),
             signout_early = coalesce((e ->> 'early')::boolean, false),
             signout_score = (e ->> 'score')::int,
             updated_at = now()
       where session_id = se.id and student_id = v_student;
      if found then v_ok := v_ok + 1; else v_skipped := v_skipped + 1; end if;
    else
      v_skipped := v_skipped + 1;
    end if;
  end loop;
  return jsonb_build_object('accepted', v_ok, 'skipped', v_skipped);
end $$;

-- ---- device: enrollment jobs from the phone app -----------------------------------
create function public.device_next_enroll_job(p_token text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  j public.enroll_jobs;
  st public.students;
begin
  update public.enroll_jobs set status = 'in_progress'
  where id = (select id from public.enroll_jobs
              where device_id = v_dev and status = 'pending'
              order by created_at limit 1
              for update skip locked)
  returning * into j;
  if j.id is null then
    return null;
  end if;
  select * into st from public.students where id = j.student_id;
  return jsonb_build_object('job_id', j.id, 'finger', j.finger, 'matric', st.matric_no,
                            'surname', st.surname, 'other_names', st.other_names);
end $$;

-- p_template: base64 of the 512-byte template, or null with p_error on failure.
create function public.device_finish_enroll_job(p_token text, p_job_id uuid,
                                                p_template text default null,
                                                p_error text default null)
returns text
language plpgsql security definer set search_path = '' as $$
declare
  v_dev uuid := public._device_id(p_token);
  j public.enroll_jobs;
  v_bytes bytea;
begin
  select * into j from public.enroll_jobs
  where id = p_job_id and device_id = v_dev and status in ('pending', 'in_progress')
  for update;
  if j.id is null then
    raise exception 'job not found or already finished' using errcode = 'P0002';
  end if;

  if p_error is null and p_template is not null then
    begin
      v_bytes := decode(p_template, 'base64');
    exception when others then
      p_error := 'template is not valid base64';
    end;
    if p_error is null and octet_length(v_bytes) <> 512 then
      p_error := 'template must be 512 bytes, got ' || octet_length(v_bytes);
    end if;
  elsif p_error is null then
    p_error := 'no template sent';
  end if;

  if p_error is not null then
    update public.enroll_jobs set status = 'failed', error = left(p_error, 500) where id = j.id;
    return 'failed';
  end if;

  insert into public.fingerprints (student_id, finger, template)
  values (j.student_id, j.finger, v_bytes)
  on conflict (student_id, finger) do update
    set template = excluded.template, created_at = now();
  update public.enroll_jobs set status = 'done', error = null where id = j.id;
  return 'done';
end $$;

-- The device has no Supabase login, so these are callable with the publishable key.
revoke all on function
  public.device_hello(text),
  public.device_list_sessions(text),
  public.device_get_session(text, uuid),
  public.device_get_templates(text, uuid, int, int),
  public.device_upload_attendance(text, uuid, jsonb),
  public.device_next_enroll_job(text),
  public.device_finish_enroll_job(text, uuid, text, text)
from public;
grant execute on function
  public.device_hello(text),
  public.device_list_sessions(text),
  public.device_get_session(text, uuid),
  public.device_get_templates(text, uuid, int, int),
  public.device_upload_attendance(text, uuid, jsonb),
  public.device_next_enroll_job(text),
  public.device_finish_enroll_job(text, uuid, text, text)
to anon, authenticated;
