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
  courses and consent; **Capture fingerprint** sends a request to the chosen
  device and shows its progress until the template is saved.
- **Sessions**: schedule exams/lectures; live view (refreshes every 10 s) with
  photos, in/out times, late/early flags; **Download CSV** opens in Excel.
- **Courses**: list (admins add/delete).
- **Admin**: approve staff (pending → invigilator/admin); register devices
  (the token is shown once) and enable/disable them.

## Supabase settings for the app

Authentication → URL Configuration: set **Site URL** to
`https://exam-attendance-device.vercel.app` and add it under **Redirect URLs**,
so "Forgot password?" emails link back to the app.
