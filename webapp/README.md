# UNILAG Attendance System — web app (phone / laptop)

Staff use this to register students, capture fingerprints through a device,
schedule sessions, watch attendance live and download reports.

**Live at:** https://exam-attendance-device.vercel.app
(Vercel redeploys automatically on every push to `main`; project root = `webapp/`.)

Plain HTML/CSS/JavaScript, no build step:

| File | Contents |
|---|---|
| `index.html` | Page shell; loads supabase-js from jsDelivr |
| `config.js` | Supabase URL and **publishable** key (safe to be public) |
| `app.js` | All screens: login, students, capture, courses, sessions, live view, admin |
| `style.css` | Mobile-first styles |
| `logo.png`, `favicon.png`, `apple-touch-icon.png`, `icon-192.png` | University of Lagos logo (background removed) and app icons |

Run locally: `python3 -m http.server 8080` in this folder, then open
http://localhost:8080.

## Screens

- **Home**: sessions today and the next 7 days.
- **Students**: search; register/edit with phone-camera photo (resized to ~50 KB),
  courses (levels 100-900) and consent; **Capture fingerprint** sends a request
  to the chosen device and shows each step ("Place the same finger again")
  until the template is saved.
- **Sessions**: schedule exams/lectures. On a session page the **Fingerprint
  device** panel shows the device (ready / taking attendance / offline) and
  sends it commands: Start on device, Allow late sign-in, Allow one early
  sign-out, Upload now, Stop device, End session. Below it, each scan appears
  live (what the device's screen used to show) with the student's photo; the
  attendance list refreshes every 5 s; **Download CSV** opens in Excel.
- **Courses**: list (admins add/delete).
- **Keep-alive**: `api/keep-alive.js` with the schedule in `vercel.json` runs a
  tiny query three times a day (Vercel Cron Jobs, free), so Supabase never
  pauses the Free plan project for inactivity. Test: open `/api/keep-alive`.
- **Live updates**: scans, capture steps and command results arrive through
  Supabase Realtime (no waiting for the next check); each page still checks
  every few seconds as a back-up.
- **Home** shows each device's status (ready / taking attendance / offline, and
  its Wi-Fi), refreshed every 5 s.
- **Devices**: add/change/remove the Wi-Fi networks each device uses (any
  staff); passwords are write-only. Also explains the device's own set-up
  Wi-Fi for when it cannot connect anywhere.
- **Admin**: approve staff (pending → invigilator/admin); register devices
  (the token is shown once) and enable/disable them.

## Supabase settings for the app

Authentication → URL Configuration: set **Site URL** to
`https://exam-attendance-device.vercel.app` and add it under **Redirect URLs**,
so "Forgot password?" emails link back to the app.
