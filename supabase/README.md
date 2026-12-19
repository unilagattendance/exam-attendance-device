# Supabase database

The cloud side of the attendance system. Apply the files in `migrations/`
in order (Supabase SQL Editor, the Supabase CLI, or the Supabase MCP
connector) to rebuild the database in a new project.

| Migration | What it creates |
|---|---|
| `..._schema.sql` | Tables (below), time zone setting (`Africa/Lagos`) |
| `..._security.sql` | Staff roles, row-level security, column limits, `session_attendance` report view, private `student-photos` bucket |
| `..._device_api.sql` | Functions the Pico calls, and `admin_create_device` |
| `..._grants.sql` | Table access for logged-in staff |
| `..._tighten.sql` | Advisor fixes: device functions for devices only, indexes |
| `..._profile_email.sql` | Staff email on profiles (for approving accounts) |
| `..._phone_control.sql` | Phone-only control: `device_commands`, `device_events`, `devices.state`, and the device functions below |
| `..._device_wifi.sql` | `device_wifi`: Wi-Fi networks per device, managed in the app (passwords write-only); `device_poll` returns `wifi_rev`; `device_get_wifi` |
| `..._realtime.sql` | Realtime for `device_events` and `device_commands` (the app sees scans and command results instantly); `device_ack_command` can carry the device's new state |
| `..._keep_alive.sql` | `keep_alive()`: a no-data query that the Vercel scheduled job calls so the Free plan project is not paused |

## Tables

| Table | Holds |
|---|---|
| `students` | Matric number, surname, other names, department, level, photo path, consent time |
| `fingerprints` | 512-byte AS608 templates, one per finger (never images) |
| `courses`, `course_registrations` | Which students take which course |
| `attendance_sessions` | An exam or lecture: course, venue, start, duration, optional device |
| `attendance` | Sign-in/out times per student per session, late/early flags, match scores |
| `devices` | Attendance devices; only a SHA-256 hash of each device's token is stored |
| `enroll_jobs` | "Capture this student's finger" requests from the phone to a device |
| `device_commands` | Commands from the app: start_session, stop, allow_late, block_late, allow_early_out, end_session, sync |
| `device_events` | What the device reports: each scan's result, capture steps, loading progress (shown live in the app) |
| `profiles` | Staff accounts and their role |

## Who can do what

| Role | Access |
|---|---|
| `pending` (every new sign-up) | Nothing until an admin approves them |
| `invigilator` | Register students, take photos, request fingerprints, schedule sessions, view attendance |
| `admin` | Everything, plus courses, devices, roles, corrections and deletions |
| Device (publishable key + device token) | Only the `device_*` functions: read its sessions' rosters and templates, upload attendance, complete enroll jobs |
| Anyone else | Nothing |

Fingerprint templates and device token hashes cannot be read through the API
by anyone; templates only leave the database via `device_get_templates` to an
authorised device.

**Make the first admin:** sign up in the app (or Supabase dashboard →
Authentication → Add user), then run in the SQL Editor:

```sql
update public.profiles set role = 'admin'
where id = (select id from auth.users where email = 'you@example.com');
```

**Register a device** (as an admin, from the app or SQL Editor while logged in):
`select admin_create_device('Device 1');` returns the device token **once**.
Enter it on the device's set-up page (http://192.168.4.1 on the
`UNILAG-Attendance-Setup` Wi-Fi) or in `wifi_config.py`; it is never shown again.

**Recommended dashboard settings:** Authentication → Sign In / Providers →
turn off "Allow new users to sign up" once your staff accounts exist.

## Device API

`POST https://<project>.supabase.co/rest/v1/rpc/<function>` with headers
`apikey: <publishable key>` and `Content-Type: application/json`.

| Function | Body | Returns |
|---|---|---|
| `device_hello` | `{"p_token"}` | Device name, server time |
| `device_list_sessions` | `{"p_token"}` | Sessions from yesterday to 7 days ahead |
| `device_get_session` | `{"p_token","p_session_id"}` | Session + student list (session.json shape) |
| `device_get_templates` | `{"p_token","p_session_id","p_offset","p_limit"}` | Up to 50 base64 templates per call |
| `device_upload_attendance` | `{"p_token","p_session_id","p_events":[log lines]}` | `{"accepted","skipped"}`; safe to resend |
| `device_next_enroll_job` | `{"p_token"}` | Next enroll request, or `null` |
| `device_finish_enroll_job` | `{"p_token","p_job_id","p_template"}` or `"p_error"` | `"done"` / `"failed"` |
| `device_poll` | `{"p_token","p_state"}` | New commands, `enroll_pending`, server time; saves the device's state; expires commands older than 10 min |
| `device_ack_command` | `{"p_token","p_command_id","p_ok","p_result","p_state"?}` | — (optional `p_state` also updates `devices.state`) |
| `device_report_events` | `{"p_token","p_events":[{kind,title,detail,matric,session_id,job_id,device_time}]}` | number stored (max 50 per call) |
| `device_get_wifi` | `{"p_token"}` | `{rev, networks:[{ssid,password}]}` newest first (called when `device_poll`'s `wifi_rev` changes) |
