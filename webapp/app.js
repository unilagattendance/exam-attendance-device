// Exam Attendance web app: staff log in to register students (details, photo,
// courses, fingerprints via the device), schedule sessions, watch attendance
// live and export reports. Plain JavaScript, no build step.
"use strict";

const cfg = window.APP_CONFIG;
const sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey);
const app = document.getElementById("app");

const FINGERS = [
  ["right_thumb", "Right thumb"], ["left_thumb", "Left thumb"],
  ["right_index", "Right index"], ["left_index", "Left index"],
  ["right_middle", "Right middle"], ["left_middle", "Left middle"],
  ["right_ring", "Right ring"], ["left_ring", "Left ring"],
  ["right_little", "Right little"], ["left_little", "Left little"],
];
const LEVELS = [100, 200, 300, 400, 500, 600, 700, 800, 900];  // 700-900: master's and doctorate
const fingerName = (f) => (FINGERS.find((x) => x[0] === f) || [f, f])[1];

const state = { session: null, profile: null, recovering: false };
let cleanups = [];  // timers to stop when leaving a page

// ---------------------------------------------------------------- helpers
// Build DOM safely (text is never parsed as HTML).
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (["value", "checked", "selected", "disabled", "hidden"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : String(kid));
  }
  return el;
}

function show(...nodes) {
  app.replaceChildren(...nodes.flat());
  window.scrollTo(0, 0);
}

function toast(msg, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = isError ? "err" : "";
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), isError ? 6000 : 3000);
}

function fail(error) {
  console.error(error);
  const msg = error?.message || String(error);
  toast(friendly(msg), true);
}

function friendly(msg) {
  if (/duplicate key.*matric/i.test(msg)) return "A student with that matric number already exists.";
  if (/duplicate key.*courses_code/i.test(msg)) return "That course code already exists.";
  if (/duplicate key.*devices_name/i.test(msg)) return "A device with that name already exists.";
  if (/violates row-level security|permission denied|admins only/i.test(msg)) return "You don't have permission to do that.";
  if (/Invalid login credentials/i.test(msg)) return "Wrong email or password.";
  if (/Failed to fetch|NetworkError/i.test(msg)) return "No internet connection. Please try again.";
  return msg;
}

const isAdmin = () => state.profile?.role === "admin";
const fullName = (s) => `${s.surname.toUpperCase()} ${s.other_names}`;
const initials = (s) => (((s.surname || "?")[0] || "") + ((s.other_names || "")[0] || "")).toUpperCase();

function fmtDateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function fmtTime(iso) {
  return iso ? new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "";
}
function minutesBetween(a, b) {
  return a && b ? Math.round((new Date(b) - new Date(a)) / 60000) : null;
}
function toLocalInput(d) {  // Date -> value for <input type=datetime-local>
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function formData(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    out[el.name] = el.type === "checkbox" ? el.checked : el.value.trim();
  }
  return out;
}

async function busy(button, fn) {
  const label = button.textContent;
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spinner" }), " ", label);
  try { return await fn(); }
  catch (e) { fail(e); }
  finally { button.disabled = false; button.textContent = label; }
}

// Signed links to private photos, cached for 50 minutes.
const photoCache = new Map();
async function photoUrls(paths) {
  const now = Date.now();
  const missing = [...new Set(paths.filter((p) => p && !(photoCache.get(p)?.exp > now)))];
  if (missing.length) {
    const { data, error } = await sb.storage.from(cfg.photoBucket).createSignedUrls(missing, 3600);
    if (!error) for (const r of data) if (r.signedUrl) photoCache.set(r.path, { url: r.signedUrl, exp: now + 50 * 60000 });
  }
  return (p) => photoCache.get(p)?.url;
}

function avatar(student, url, big = false) {
  const cls = "avatar" + (big ? " big" : "");
  return url ? h("img", { class: cls, src: url, alt: "", loading: "lazy" }) : h("div", { class: cls }, initials(student));
}

// Shrink a camera photo to at most 600 px and JPEG, so uploads are small (~50 KB).
function resizeImage(file, max = 600) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, max / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      c.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not read the photo"))), "image/jpeg", 0.82);
      URL.revokeObjectURL(img.src);
    };
    img.onerror = () => reject(new Error("That file is not a photo"));
    img.src = URL.createObjectURL(file);
  });
}

function download(filename, text) {
  const a = h("a", { href: URL.createObjectURL(new Blob([text], { type: "text/csv" })), download: filename });
  document.body.append(a);
  a.click();
  a.remove();
}
const csvCell = (v) => {
  const s = v == null ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

// ---------------------------------------------------------------- routing
const routes = [
  [/^#\/$/, viewHome],
  [/^#\/students$/, viewStudents],
  [/^#\/students\/new$/, () => viewStudentForm(null)],
  [/^#\/students\/([\w-]+)\/edit$/, (id) => viewStudentForm(id)],
  [/^#\/students\/([\w-]+)$/, viewStudent],
  [/^#\/courses$/, viewCourses],
  [/^#\/sessions$/, viewSessions],
  [/^#\/sessions\/new$/, viewSessionForm],
  [/^#\/sessions\/([\w-]+)$/, viewSession],
  [/^#\/admin$/, viewAdmin],
  [/^#\/devices$/, viewDevices],
];

async function route() {
  cleanups.forEach((fn) => fn());
  cleanups = [];
  if (state.recovering) return viewSetPassword();
  if (!state.session) return viewLogin();
  if (!state.profile) await loadProfile();
  if (!["invigilator", "admin"].includes(state.profile?.role)) return viewPending();

  drawNav();
  const hash = location.hash || "#/";
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      try { await fn(...m.slice(1)); } catch (e) { fail(e); }
      return;
    }
  }
  location.hash = "#/";
}

function drawNav() {
  const top = document.getElementById("topbar");
  top.hidden = false;
  const items = [["#/", "Home"], ["#/students", "Students"], ["#/sessions", "Sessions"], ["#/courses", "Courses"], ["#/devices", "Devices"]];
  if (isAdmin()) items.push(["#/admin", "Admin"]);
  const here = location.hash || "#/";
  document.getElementById("nav").replaceChildren(
    ...items.map(([href, label]) => h("a", { href, class: (href === "#/" ? here === "#/" : here.startsWith(href)) ? "active" : "" }, label)),
    h("button", { onclick: () => sb.auth.signOut() }, "Sign out"),
  );
}

async function loadProfile() {
  const { data, error } = await sb.from("profiles").select("id, full_name, email, role").eq("id", state.session.user.id).maybeSingle();
  if (error) fail(error);
  state.profile = data;
}

// ---------------------------------------------------------------- auth views
function viewLogin() {
  document.getElementById("topbar").hidden = true;
  const form = h("form", { class: "card narrow", onsubmit: async (e) => {
    e.preventDefault();
    const { email, password } = formData(form);
    await busy(form.querySelector("button"), async () => {
      const { error } = await sb.auth.signInWithPassword({ email, password });
      if (error) throw error;
    });
  } },
    h("div", { class: "login-head" },
      h("img", { src: "logo.png", alt: "University of Lagos logo" }),
      h("h1", {}, "UNILAG Attendance System"),
      h("p", { class: "muted" }, "Exam and lecture attendance · Staff sign in")),
    h("label", {}, "Email"), h("input", { name: "email", type: "email", required: true, autocomplete: "username" }),
    h("label", {}, "Password"), h("input", { name: "password", type: "password", required: true, autocomplete: "current-password" }),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Sign in")),
    h("p", { class: "small" }, h("a", { href: "#", onclick: async (e) => {
      e.preventDefault();
      const email = form.elements.email.value.trim();
      if (!email) return toast("Type your email first, then tap this link.", true);
      const { error } = await sb.auth.resetPasswordForEmail(email, { redirectTo: location.origin + location.pathname });
      error ? fail(error) : toast("If that email has an account, a reset link is on its way.");
    } }, "Forgot password?")),
  );
  show(form);
}

function viewSetPassword() {
  document.getElementById("topbar").hidden = true;
  const form = h("form", { class: "card narrow", onsubmit: async (e) => {
    e.preventDefault();
    const { password, confirm } = formData(form);
    if (password.length < 8) return toast("Use at least 8 characters.", true);
    if (password !== confirm) return toast("The passwords do not match.", true);
    await busy(form.querySelector("button"), async () => {
      const { error } = await sb.auth.updateUser({ password });
      if (error) throw error;
      state.recovering = false;
      toast("Password changed.");
      location.hash = "#/";
      route();
    });
  } },
    h("div", { class: "login-head" }, h("img", { src: "logo.png", alt: "" }), h("h1", {}, "Choose a new password")),
    h("label", {}, "New password"), h("input", { name: "password", type: "password", required: true, autocomplete: "new-password" }),
    h("label", {}, "Repeat it"), h("input", { name: "confirm", type: "password", required: true, autocomplete: "new-password" }),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Save password")),
  );
  show(form);
}

function viewPending() {
  document.getElementById("topbar").hidden = true;
  show(h("div", { class: "card narrow center" },
    h("img", { src: "logo.png", alt: "", style: "width:88px;height:88px" }),
    h("h1", {}, "Waiting for approval"),
    h("p", {}, `You are signed in as ${state.session.user.email}.`),
    h("p", { class: "muted" }, "An admin needs to approve your account before you can see student data. Ask them to open Admin → Staff."),
    h("div", { class: "actions", style: "justify-content:center" },
      h("button", { class: "secondary", onclick: async () => { await loadProfile(); route(); } }, "Check again"),
      h("button", { class: "secondary", onclick: () => sb.auth.signOut() }, "Sign out")),
  ));
}

// ---------------------------------------------------------------- home
async function viewHome() {
  const from = new Date(); from.setHours(0, 0, 0, 0);
  const to = new Date(from); to.setDate(to.getDate() + 8);
  const { data: sessions, error } = await sb.from("attendance_sessions")
    .select("id, kind, title, venue, starts_at, duration_min, status, courses(code, title)")
    .gte("starts_at", from.toISOString()).lt("starts_at", to.toISOString()).order("starts_at");
  if (error) throw error;
  const name = state.profile.full_name || state.profile.email || "";
  const deviceBox = h("div", { class: "card" }, h("p", { class: "muted small" }, "Checking devices…"));
  show(
    h("h1", {}, `Welcome${name ? ", " + name : ""}`),
    h("div", { class: "actions" },
      h("a", { class: "btn", href: "#/students/new" }, "+ Register student"),
      h("a", { class: "btn secondary", href: "#/sessions/new" }, "+ Schedule session")),
    h("h2", {}, "Fingerprint devices"),
    deviceBox,
    h("h2", {}, "Today and the next 7 days"),
    sessions.length ? h("div", { class: "card" }, sessionList(sessions)) : h("p", { class: "muted" }, "No sessions scheduled. Tap “Schedule session” to add one."),
  );
  const refresh = async () => {
    const { data } = await sb.from("devices").select("id, name, active, last_seen_at, state").eq("active", true).order("name");
    if (!data) return;
    setKids(deviceBox,
      data.length ? h("ul", { class: "list" }, data.map((d) => h("li", {},
        deviceBadge(d),
        h("div", { class: "grow" }, h("div", { class: "title" }, d.name), h("div", { class: "small muted" }, deviceLine(d),
          isOnline(d) && d.state?.wifi ? " · Wi-Fi: " + d.state.wifi : "")),
        isOnline(d) && d.state?.mode === "attendance" && d.state?.session_id
          ? h("a", { class: "btn small secondary", href: `#/sessions/${d.state.session_id}` }, "Open session") : null)))
        : h("p", { class: "muted small" }, isAdmin() ? "No devices yet. Register one under Admin." : "No devices registered yet."),
      h("div", { class: "actions", style: "margin-top:0.4rem" }, h("a", { class: "btn small secondary", href: "#/devices" }, "Devices and Wi-Fi")));
  };
  await refresh();
  const timer = setInterval(refresh, 5000);
  cleanups.push(() => clearInterval(timer));
}

function deviceBadge(d) {
  const st = d.state || {};
  if (!isOnline(d)) return h("span", { class: "badge grey" }, "offline");
  if (st.mode === "attendance") return h("span", { class: "badge green" }, "taking attendance");
  return h("span", { class: "badge" }, "ready");
}

// ---------------------------------------------------------------- devices + Wi-Fi
const SETUP_WIFI = { ssid: "UNILAG-Attendance-Setup", password: "unilag2026", address: "192.168.4.1" };

async function viewDevices() {
  const [{ data: devices, error }, { data: nets, error: e2 }] = await Promise.all([
    sb.from("devices").select("id, name, active, last_seen_at, state").order("name"),
    sb.from("device_wifi").select("id, device_id, ssid, created_at").order("created_at", { ascending: false }),
  ]);
  if (error) throw error;
  if (e2) throw e2;
  if (!devices.length) {
    return show(h("h1", {}, "Devices"), h("div", { class: "notice warn" }, isAdmin() ? "No devices yet. Register one under Admin → Devices." : "No devices registered yet. Ask an administrator."));
  }
  const statusBoxes = {};
  show(
    h("h1", {}, "Devices"),
    devices.map((d) => {
      const status = h("div", {});
      statusBoxes[d.id] = status;
      const mine = nets.filter((n) => n.device_id === d.id);
      const ssid = h("input", { name: "ssid", required: true, maxlength: 32, placeholder: "e.g. LT1 Hotspot", autocapitalize: "none", autocorrect: "off" });
      const pw = h("input", { name: "password", type: "password", maxlength: 63, placeholder: "8 or more characters" });
      const form = h("form", { onsubmit: async (e) => {
        e.preventDefault();
        const name = ssid.value.trim(), pass = pw.value;
        if (!name) return toast("Enter the network name.", true);
        if (pass && (pass.length < 8 || pass.length > 63)) return toast("Wi-Fi passwords are 8 to 63 characters.", true);
        await busy(form.querySelector("button[type=submit]"), async () => {
          await sb.from("device_wifi").delete().eq("device_id", d.id).eq("ssid", name);   // replace an old password
          const { error } = await sb.from("device_wifi").insert({ device_id: d.id, ssid: name, password: pass });
          if (error) throw error;
          toast(isOnline(d) ? `Saved. ${d.name} picks it up within a few seconds.` : `Saved. ${d.name} picks it up next time it is online.`);
          route();
        });
      } },
        h("div", { class: "grid2" },
          h("div", {}, h("label", {}, "Wi-Fi / hotspot name"), ssid),
          h("div", {}, h("label", {}, "Password"), pw)),
        h("label", { class: "check" }, h("input", { type: "checkbox", onchange: (e) => (pw.type = e.target.checked ? "text" : "password") }), "Show password"),
        h("div", { class: "actions" }, h("button", { type: "submit" }, "Save network")));
      return h("div", { class: "card" },
        h("h2", { style: "margin-top:0" }, d.name),
        status,
        h("h2", {}, "Wi-Fi networks"),
        h("p", { class: "small muted" }, "The device tries these networks (2.4 GHz only), and remembers the last one that worked. Passwords are stored securely and cannot be viewed again."),
        mine.length ? h("ul", { class: "list" }, mine.map((n) => h("li", {},
          h("div", { class: "grow" }, h("div", { class: "title" }, n.ssid), h("div", { class: "small muted" }, "Added " + fmtDateTime(n.created_at))),
          h("button", { class: "danger small", onclick: async (e) => {
            if (!confirm(`Remove the network “${n.ssid}” from ${d.name}?`)) return;
            await busy(e.target, async () => {
              const { error } = await sb.from("device_wifi").delete().eq("id", n.id);
              if (error) throw error;
              route();
            });
          } }, "Remove"))))
          : h("p", { class: "muted small" }, "No networks saved in the app yet."),
        h("h2", {}, "Add or change a network"),
        form);
    }),
    h("div", { class: "card" },
      h("h2", { style: "margin-top:0" }, "Device can't connect anywhere?"),
      h("p", {}, "If a device cannot reach any network it knows (for example at a new venue), after about a minute it opens its own Wi-Fi so you can give it a network from any phone:"),
      h("ol", {},
        h("li", {}, `On your phone, join the Wi-Fi “${SETUP_WIFI.ssid}” (password: ${SETUP_WIFI.password}). The device's red light blinks in this mode.`),
        h("li", {}, `Open the browser and go to ${SETUP_WIFI.address}`),
        h("li", {}, "Enter the hotspot or Wi-Fi name and password, then tap Save and connect."),
        h("li", {}, "Reconnect your phone to your normal network. The device restarts and shows as ready here within a minute.")),
      isAdmin() ? h("p", { class: "small muted" }, "To register a new device, go to Admin → Devices.") : null),
  );
  const draw = (list) => list.forEach((d) => {
    const box = statusBoxes[d.id];
    if (!box) return;
    const st = d.state || {};
    setKids(box,
      h("div", { class: "row wrap", style: "gap:0.5rem" }, deviceBadge(d), h("span", { class: "small muted" }, deviceLine(d))),
      isOnline(d) ? h("div", { class: "small", style: "margin-top:0.4rem" },
        h("div", {}, "Connected to: ", h("b", {}, st.wifi || "unknown")),
        st.networks && st.networks.length ? h("div", { class: "muted" }, "Networks on the device: " + st.networks.join(", ")) : null) : null,
      !d.active ? h("div", { class: "notice warn" }, "This device is disabled (Admin → Devices).") : null);
  });
  draw(devices);
  const timer = setInterval(async () => {
    const { data } = await sb.from("devices").select("id, name, active, last_seen_at, state").order("name");
    if (data) draw(data);
  }, 5000);
  cleanups.push(() => clearInterval(timer));
}

function sessionList(sessions) {
  return h("ul", { class: "list" }, sessions.map((s) => h("li", {},
    h("a", { class: "rowlink", href: `#/sessions/${s.id}` },
      h("div", { class: "grow" },
        h("div", { class: "title ellipsis" }, `${s.courses?.code} · ${s.title || s.courses?.title || ""}`),
        h("div", { class: "small muted" }, `${fmtDateTime(s.starts_at)} · ${s.venue || "no venue"} · ${s.duration_min} min`)),
      h("span", { class: "badge " + (s.kind === "exam" ? "" : "grey") }, s.kind),
      s.status === "closed" ? h("span", { class: "badge grey" }, "closed") : null),
  )));
}

// ---------------------------------------------------------------- students
async function viewStudents() {
  const search = h("input", { type: "search", placeholder: "Search by name or matric number", value: sessionStorage.getItem("studentSearch") || "" });
  const listBox = h("div", { class: "card" }, h("p", { class: "muted" }, "Loading…"));
  show(
    h("div", { class: "row" }, h("h1", { class: "grow" }, "Students"), h("a", { class: "btn small", href: "#/students/new" }, "+ Add")),
    search, h("div", { style: "height:0.8rem" }), listBox,
  );

  let timer;
  const load = async () => {
    const q = search.value.trim().replace(/[,()%*\\"]/g, " ").trim();
    sessionStorage.setItem("studentSearch", search.value);
    let query = sb.from("students").select("id, matric_no, surname, other_names, department, level, photo_path, fingerprints(finger)").order("surname").limit(100);
    if (q) query = query.or(`matric_no.ilike."*${q}*",surname.ilike."*${q}*",other_names.ilike."*${q}*"`);
    const { data, error } = await query;
    if (error) return fail(error);
    const url = await photoUrls(data.map((s) => s.photo_path));
    listBox.replaceChildren(data.length ? h("ul", { class: "list" }, data.map((s) => h("li", {},
      h("a", { class: "rowlink", href: `#/students/${s.id}` },
        avatar(s, url(s.photo_path)),
        h("div", { class: "grow" },
          h("div", { class: "title ellipsis" }, fullName(s)),
          h("div", { class: "small muted" }, [s.matric_no, s.department, s.level && `${s.level}L`].filter(Boolean).join(" · "))),
        s.fingerprints.length
          ? h("span", { class: "badge green" }, `${s.fingerprints.length} finger${s.fingerprints.length > 1 ? "s" : ""}`)
          : h("span", { class: "badge amber" }, "no fingerprint")),
    ))) : h("p", { class: "muted" }, q ? "No students match that search." : "No students yet. Tap “+ Add”."));
  };
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 300); });
  load();
}

async function viewStudentForm(id) {
  const [{ data: courses, error: e1 }, studentRes] = await Promise.all([
    sb.from("courses").select("id, code, title").order("code"),
    id ? sb.from("students").select("*, course_registrations(course_id)").eq("id", id).single() : Promise.resolve({ data: null }),
  ]);
  if (e1) throw e1;
  if (studentRes.error) throw studentRes.error;
  const s = studentRes.data || {};
  const registered = new Set((s.course_registrations || []).map((r) => r.course_id));

  let newPhoto = null;
  const url = s.photo_path ? (await photoUrls([s.photo_path]))(s.photo_path) : null;
  const preview = h("div", {}, avatar(s.surname ? s : { surname: "?", other_names: "" }, url, true));
  const fileInput = h("input", { type: "file", accept: "image/*", capture: "user", onchange: async () => {
    const file = fileInput.files[0];
    if (!file) return;
    try {
      newPhoto = await resizeImage(file);
      preview.replaceChildren(h("img", { class: "avatar big", src: URL.createObjectURL(newPhoto), alt: "" }));
    } catch (e) { fail(e); }
  } });

  const form = h("form", { class: "card", onsubmit: async (e) => {
    e.preventDefault();
    await busy(form.querySelector("button[type=submit]"), () => saveStudent(form, s, newPhoto, registered));
  } },
    h("div", { class: "photo-picker" }, preview,
      h("div", {},
        h("button", { type: "button", class: "secondary", onclick: () => fileInput.click() }, url || newPhoto ? "Retake photo" : "Take photo"),
        h("p", { class: "small muted" }, "Face the camera in good light."),
        fileInput)),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Surname"), h("input", { name: "surname", required: true, value: s.surname || "" })),
      h("div", {}, h("label", {}, "Other names"), h("input", { name: "other_names", required: true, value: s.other_names || "" }))),
    h("label", {}, "Matric number"), h("input", { name: "matric_no", required: true, value: s.matric_no || "", autocapitalize: "characters" }),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Department"), h("input", { name: "department", value: s.department || "" })),
      h("div", {}, h("label", {}, "Level"), h("select", { name: "level" },
        h("option", { value: "" }, "—"),
        LEVELS.map((l) => h("option", { value: l, selected: s.level === l }, `${l}`))))),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Email (optional)"), h("input", { name: "email", type: "email", value: s.email || "" })),
      h("div", {}, h("label", {}, "Phone (optional)"), h("input", { name: "phone", type: "tel", value: s.phone || "" }))),
    h("label", {}, "Courses"),
    courses.length
      ? h("div", { class: "card", style: "max-height:220px;overflow:auto;margin:0" }, courses.map((c) =>
          h("label", { class: "check" }, h("input", { type: "checkbox", name: `course:${c.id}`, checked: registered.has(c.id) }), `${c.code} — ${c.title}`)))
      : h("p", { class: "small muted" }, isAdmin() ? "No courses yet — add them under Courses." : "No courses yet — ask an admin to add them."),
    h("label", { class: "check" },
      h("input", { type: "checkbox", name: "consent", checked: !!s.consent_at }),
      h("span", {}, "The student agrees to their fingerprint and photo being stored for attendance only.")),
    h("div", { class: "actions" },
      h("button", { type: "submit" }, id ? "Save changes" : "Save student"),
      h("a", { class: "btn secondary", href: id ? `#/students/${id}` : "#/students" }, "Cancel")),
  );
  show(h("h1", {}, id ? "Edit student" : "Register student"), form);
}

async function saveStudent(form, existing, newPhoto, registered) {
  const f = formData(form);
  const row = {
    surname: f.surname,
    other_names: f.other_names,
    matric_no: f.matric_no.toUpperCase().replace(/\s+/g, ""),
    department: f.department || null,
    level: f.level ? Number(f.level) : null,
    email: f.email || null,
    phone: f.phone || null,
    consent_at: f.consent ? (existing.consent_at || new Date().toISOString()) : null,
  };
  let id = existing.id;
  if (id) {
    const { error } = await sb.from("students").update(row).eq("id", id);
    if (error) throw error;
  } else {
    const { data, error } = await sb.from("students").insert(row).select("id").single();
    if (error) throw error;
    id = data.id;
    existing.id = id;  // if a later step fails, "Save" again updates instead of duplicating
  }

  if (newPhoto) {
    const path = `${id}.jpg`;
    const { error } = await sb.storage.from(cfg.photoBucket).upload(path, newPhoto, { upsert: true, contentType: "image/jpeg" });
    if (error) throw error;
    photoCache.delete(path);
    const { error: e2 } = await sb.from("students").update({ photo_path: path }).eq("id", id);
    if (e2) throw e2;
  }

  const wanted = new Set(Object.keys(f).filter((k) => k.startsWith("course:") && f[k]).map((k) => k.slice(7)));
  const add = [...wanted].filter((c) => !registered.has(c)).map((course_id) => ({ course_id, student_id: id }));
  const remove = [...registered].filter((c) => !wanted.has(c));
  if (add.length) {
    const { error } = await sb.from("course_registrations").insert(add);
    if (error) throw error;
    add.forEach((a) => registered.add(a.course_id));
  }
  if (remove.length) {
    const { error } = await sb.from("course_registrations").delete().eq("student_id", id).in("course_id", remove);
    if (error) throw error;
    remove.forEach((c) => registered.delete(c));
  }
  toast("Saved.");
  location.hash = `#/students/${id}`;
}

async function viewStudent(id) {
  const [{ data: s, error }, { data: devices, error: e2 }] = await Promise.all([
    sb.from("students").select("*, course_registrations(courses(code, title)), fingerprints(id, finger, created_at)").eq("id", id).single(),
    sb.from("devices").select("id, name, active, last_seen_at, state").eq("active", true).order("name"),
  ]);
  if (error) throw error;
  if (e2) throw e2;
  const url = s.photo_path ? (await photoUrls([s.photo_path]))(s.photo_path) : null;
  const enrolled = new Set(s.fingerprints.map((f) => f.finger));

  const fpList = h("ul", { class: "list" }, s.fingerprints.length ? s.fingerprints.map((f) => h("li", {},
    h("div", { class: "grow" }, h("div", { class: "title" }, fingerName(f.finger)), h("div", { class: "small muted" }, "Captured " + fmtDateTime(f.created_at))),
    isAdmin() ? h("button", { class: "danger small", onclick: async (e) => {
      if (!confirm(`Delete the ${fingerName(f.finger)} fingerprint?`)) return;
      await busy(e.target, async () => {
        const { error } = await sb.from("fingerprints").delete().eq("id", f.id);
        if (error) throw error;
        route();
      });
    } }, "Delete") : null,
  )) : h("li", { class: "muted" }, "No fingerprints yet."));

  show(
    h("div", { class: "card" },
      h("div", { class: "row wrap" },
        avatar(s, url, true),
        h("div", { class: "grow" },
          h("h1", { style: "margin-bottom:0.3rem" }, fullName(s)),
          h("div", { class: "mono" }, s.matric_no),
          h("div", { class: "muted small" }, [s.department, s.level && `${s.level} level`, s.email, s.phone].filter(Boolean).join(" · ")),
          h("div", { style: "margin-top:0.5rem" },
            s.consent_at ? h("span", { class: "badge green" }, "consent given") : h("span", { class: "badge amber" }, "no consent recorded")))),
      h("h2", {}, "Courses"),
      s.course_registrations.length
        ? h("div", { class: "row wrap" }, s.course_registrations.map((r) => h("span", { class: "badge" }, r.courses.code)))
        : h("p", { class: "muted small" }, "Not registered for any course."),
      h("div", { class: "actions" },
        h("a", { class: "btn secondary small", href: `#/students/${id}/edit` }, "Edit details / photo / courses"),
        isAdmin() ? h("button", { class: "danger small", onclick: async (e) => {
          if (!confirm(`Delete ${fullName(s)} and all their fingerprints and attendance? This cannot be undone.`)) return;
          await busy(e.target, async () => {
            if (s.photo_path) await sb.storage.from(cfg.photoBucket).remove([s.photo_path]);
            const { error } = await sb.from("students").delete().eq("id", id);
            if (error) throw error;
            toast("Student deleted.");
            location.hash = "#/students";
          });
        } }, "Delete student") : null)),
    h("div", { class: "card" }, h("h2", { style: "margin-top:0" }, "Fingerprints"), fpList, captureBox(s, devices, enrolled)),
  );
}

// Replace an element's children, skipping empty (null/false) entries;
// the browser's own replaceChildren would print them as the word "null".
const setKids = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k != null && k !== false));

// ---------------------------------------------------------------- the device
// The device has no screen or buttons: the app sends it commands and shows
// what it reports (state + events).
const isOnline = (d) => !!(d && d.last_seen_at && Date.now() - Date.parse(d.last_seen_at) < 20000);
function deviceLine(d) {
  if (!d) return "no device";
  const st = d.state || {};
  if (!isOnline(d)) return d.last_seen_at ? "offline · last seen " + fmtDateTime(d.last_seen_at) : "offline · never connected";
  if (st.mode === "attendance") return "online · taking attendance for " + (st.course || "a session");
  return "online · ready";
}

// Realtime: the database tells the app the moment a row changes (free on
// Supabase's free plan). Returns a function that stops listening; the
// listener also stops when the page changes. Callers keep a slow poll as a
// back-up in case the live connection is blocked.
function listen(table, filter, onChange, events = "*") {
  let ready;
  const subscribed = new Promise((r) => (ready = r));
  const ch = sb.channel(`${table}-${Math.random().toString(36).slice(2)}`)
    .on("postgres_changes", { event: events, schema: "public", table, filter }, (p) => onChange(p.new || {}, p))
    .subscribe((status) => { if (status !== "CLOSED") ready(status); });
  let off = false;
  const stop = () => { if (!off) { off = true; sb.removeChannel(ch); } };
  cleanups.push(stop);
  stop.subscribed = Promise.race([subscribed, new Promise((r) => setTimeout(() => r("TIMED_OUT"), 2500))]);
  return stop;
}

const newId = () => (crypto.randomUUID ? crypto.randomUUID() : null);

async function sendCommand(deviceId, command, sessionId = null, waitMs = 20000) {
  // Listen for the result first, then send, so an instant reply is not missed.
  const cmdId = newId();
  let resolveDone;
  const done = new Promise((r) => (resolveDone = r));
  const isFinal = (c) => c && (c.status === "done" || c.status === "failed");
  const stopListening = cmdId ? listen("device_commands", `id=eq.${cmdId}`, (c) => { if (isFinal(c)) resolveDone(c); }, "UPDATE") : null;
  if (stopListening) await stopListening.subscribed;
  const row = { device_id: deviceId, command, session_id: sessionId };
  if (cmdId) row.id = cmdId;
  const { data, error } = await sb.from("device_commands").insert(row).select("id").single();
  if (error) { if (stopListening) stopListening(); throw error; }
  const until = Date.now() + waitMs;
  let result = null;
  while (!result && Date.now() < until) {
    // Wait for the live update, or check by hand every 3 s as a back-up.
    result = await Promise.race([done, new Promise((r) => setTimeout(() => r(null), 3000))]);
    if (!result) {
      const { data: c } = await sb.from("device_commands").select("status, result").eq("id", data.id).single();
      if (isFinal(c)) result = c;
    }
  }
  if (stopListening) stopListening();
  if (result) return result;
  await sb.from("device_commands").update({ status: "cancelled" }).eq("id", data.id).eq("status", "pending");
  return { status: "timeout", result: "the device did not respond - check it is switched on and has Wi-Fi" };
}

// How each kind of scan result is coloured.
const EVENT_STYLE = { in: "ok", late_in: "ok", out: "ok", repeat: "info", info: "info",
  already_in: "warn", already_out: "warn", early_out: "warn", too_early: "warn", scan_failed: "warn",
  late: "err", closed: "err", not_registered: "err", not_recognised: "err", error: "err" };

// Ask a device to capture a finger, then follow the request until it finishes.
function captureBox(student, devices, enrolled) {
  const box = h("div", {});
  if (!student.consent_at) {
    box.append(h("div", { class: "notice warn" }, "Record the student's consent (Edit details) before capturing fingerprints."));
    return box;
  }
  if (!devices.length) {
    box.append(h("div", { class: "notice warn" }, isAdmin() ? "No devices registered yet. Add one under Admin → Devices." : "No devices registered yet. Ask an admin to add one."));
    return box;
  }
  const deviceSel = h("select", {}, devices.map((d) => h("option", { value: d.id, selected: d.id === localStorage.getItem("lastDevice") }, `${d.name} (${isOnline(d) ? (d.state?.mode === "attendance" ? "busy" : "ready") : "offline"})`)));
  const nextFinger = FINGERS.find(([f]) => !enrolled.has(f))?.[0] || "right_thumb";
  const fingerSel = h("select", {}, FINGERS.map(([f, label]) => h("option", { value: f, selected: f === nextFinger }, label + (enrolled.has(f) ? " (replace)" : ""))));
  const status = h("div", {});
  const startBtn = h("button", { onclick: () => start() }, "Capture fingerprint");
  box.append(h("h2", {}, "Capture a fingerprint"),
    h("div", { class: "grid2" }, h("div", {}, h("label", {}, "Device"), deviceSel), h("div", {}, h("label", {}, "Finger"), fingerSel)),
    h("div", { class: "actions" }, startBtn), status);

  let poll, jobId, startedAt;
  const stop = () => { clearInterval(poll); poll = null; startBtn.disabled = false; if (stopListeningJob) { stopListeningJob(); stopListeningJob = null; } };
  cleanups.push(stop);

  const say = (cls, ...msg) => status.replaceChildren(h("div", { class: "notice " + cls }, ...msg));

  async function start() {
    localStorage.setItem("lastDevice", deviceSel.value);
    startBtn.disabled = true;
    const { data, error } = await sb.from("enroll_jobs")
      .insert({ device_id: deviceSel.value, student_id: student.id, finger: fingerSel.value })
      .select("id").single();
    if (error) { stop(); return fail(error); }
    jobId = data.id;
    startedAt = Date.now();
    const d = devices.find((x) => x.id === deviceSel.value);
    const hint = !isOnline(d) ? " The device looks offline - switch it on and check its Wi-Fi."
      : d.state?.mode === "attendance" ? " The device is taking attendance; open that session and press Stop device first." : "";
    say("info", h("span", { class: "spinner" }), " Sent to the device. Waiting for it to pick up the request…" + hint,
      h("div", { class: "actions" }, h("button", { class: "secondary small", onclick: cancel }, "Cancel")));
    // Each step the device reports arrives at once; the result follows a moment later.
    const stopListening = listen("device_events", `job_id=eq.${jobId}`, (ev) => {
      if (!poll) return;
      showStep(ev.title);
      setTimeout(check, 400);
    }, "INSERT");
    stopListeningJob = stopListening;
    poll = setInterval(check, 1500);
  }

  let stopListeningJob = null;
  const showStep = (title) => {
    const step = title || `Place the ${fingerName(fingerSel.value).toLowerCase()} on the sensor`;
    say("info", h("div", { class: "step-big" }, h("span", { class: "spinner" }), " ", step),
      h("div", { class: "small" }, `${student.surname.toUpperCase()}: place the ${fingerName(fingerSel.value).toLowerCase()} on the sensor, lift it, and place it again when asked.`));
  };

  async function check() {
    const { data, error } = await sb.from("enroll_jobs").select("status, error").eq("id", jobId).single();
    if (error) return;
    if (!poll) return;
    if (data.status === "in_progress") {
      const { data: ev } = await sb.from("device_events").select("title").eq("job_id", jobId).order("id", { ascending: false }).limit(1);
      if (poll) showStep(ev && ev[0] ? ev[0].title : null);
    } else if (data.status === "done") {
      stop();
      say("ok", "✅ Fingerprint saved.");
      setTimeout(route, 1500);
    } else if (data.status === "failed") {
      stop();
      say("err", "❌ " + (data.error || "Capture failed") + ". Try again.");
    } else if (data.status === "cancelled") {
      stop();
      say("warn", "Cancelled.");
    } else if (Date.now() - startedAt > 120000) {
      await cancel();
      say("warn", "The device did not respond within 2 minutes. Check it is switched on, has Wi-Fi and is not taking attendance, then try again.");
    }
  }

  async function cancel() {
    await sb.from("enroll_jobs").update({ status: "cancelled" }).eq("id", jobId).eq("status", "pending");
    stop();
    say("warn", "Cancelled.");
  }
  return box;
}

// ---------------------------------------------------------------- courses
async function viewCourses() {
  const { data, error } = await sb.from("courses").select("id, code, title, department, level, course_registrations(count)").order("code");
  if (error) throw error;
  const form = isAdmin() ? h("form", { class: "card", onsubmit: async (e) => {
    e.preventDefault();
    const f = formData(form);
    await busy(form.querySelector("button"), async () => {
      const { error } = await sb.from("courses").insert({
        code: f.code.toUpperCase().replace(/\s+/g, " "), title: f.title,
        department: f.department || null, level: f.level ? Number(f.level) : null,
      });
      if (error) throw error;
      toast("Course added.");
      route();
    });
  } },
    h("h2", { style: "margin-top:0" }, "Add a course"),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Code"), h("input", { name: "code", required: true, placeholder: "CSC 401", autocapitalize: "characters" })),
      h("div", {}, h("label", {}, "Title"), h("input", { name: "title", required: true, placeholder: "Data Structures" }))),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Department"), h("input", { name: "department" })),
      h("div", {}, h("label", {}, "Level"), h("select", { name: "level" }, h("option", { value: "" }, "—"), LEVELS.map((l) => h("option", { value: l }, l))))),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Add course")),
  ) : null;

  show(
    h("h1", {}, "Courses"),
    h("div", { class: "card" }, data.length ? h("ul", { class: "list" }, data.map((c) => h("li", {},
      h("div", { class: "grow" },
        h("div", { class: "title" }, `${c.code} — ${c.title}`),
        h("div", { class: "small muted" }, [c.department, c.level && `${c.level}L`, `${c.course_registrations[0]?.count || 0} students`].filter(Boolean).join(" · "))),
      isAdmin() ? h("button", { class: "danger small", onclick: async (e) => {
        if (!confirm(`Delete ${c.code}? Students' registrations for it will be removed.`)) return;
        await busy(e.target, async () => {
          const { error } = await sb.from("courses").delete().eq("id", c.id);
          if (error) throw /foreign key/i.test(error.message) ? new Error("This course has sessions. Delete its sessions first.") : error;
          route();
        });
      } }, "Delete") : null,
    ))) : h("p", { class: "muted" }, "No courses yet.")),
    form,
  );
}

// ---------------------------------------------------------------- sessions
async function viewSessions() {
  const since = new Date(); since.setDate(since.getDate() - 60);
  const { data, error } = await sb.from("attendance_sessions")
    .select("id, kind, title, venue, starts_at, duration_min, status, courses(code, title)")
    .gte("starts_at", since.toISOString()).order("starts_at", { ascending: false }).limit(200);
  if (error) throw error;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const upcoming = data.filter((s) => new Date(s.starts_at) >= today).reverse();
  const past = data.filter((s) => new Date(s.starts_at) < today);
  show(
    h("div", { class: "row" }, h("h1", { class: "grow" }, "Sessions"), h("a", { class: "btn small", href: "#/sessions/new" }, "+ Schedule")),
    h("h2", {}, "Today and upcoming"),
    upcoming.length ? h("div", { class: "card" }, sessionList(upcoming)) : h("p", { class: "muted" }, "None."),
    h("h2", {}, "Past (last 60 days)"),
    past.length ? h("div", { class: "card" }, sessionList(past)) : h("p", { class: "muted" }, "None."),
  );
}

async function viewSessionForm() {
  const [{ data: courses, error }, { data: devices }] = await Promise.all([
    sb.from("courses").select("id, code, title").order("code"),
    sb.from("devices").select("id, name").eq("active", true).order("name"),
  ]);
  if (error) throw error;
  if (!courses.length) {
    return show(h("h1", {}, "Schedule a session"), h("div", { class: "notice warn" }, "Add a course first (Courses page)."));
  }
  const start = new Date(); start.setDate(start.getDate() + 1); start.setHours(9, 0, 0, 0);
  const form = h("form", { class: "card", onsubmit: async (e) => {
    e.preventDefault();
    const f = formData(form);
    await busy(form.querySelector("button[type=submit]"), async () => {
      const { data, error } = await sb.from("attendance_sessions").insert({
        course_id: f.course_id, kind: f.kind, title: f.title || null, venue: f.venue || null,
        starts_at: new Date(f.starts_at).toISOString(), duration_min: Number(f.duration_min),
        device_id: f.device_id || null,
      }).select("id").single();
      if (error) throw error;
      toast("Session scheduled.");
      location.hash = `#/sessions/${data.id}`;
    });
  } },
    h("label", {}, "Course"), h("select", { name: "course_id", required: true }, courses.map((c) => h("option", { value: c.id }, `${c.code} — ${c.title}`))),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Type"), h("select", { name: "kind" }, h("option", { value: "exam" }, "Exam (sign in + sign out)"), h("option", { value: "lecture" }, "Lecture (sign in only)"))),
      h("div", {}, h("label", {}, "Venue"), h("input", { name: "venue", placeholder: "LT1" }))),
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Starts"), h("input", { name: "starts_at", type: "datetime-local", required: true, value: toLocalInput(start) })),
      h("div", {}, h("label", {}, "Duration (minutes)"), h("input", { name: "duration_min", type: "number", min: 1, max: 1440, required: true, value: 180 }))),
    h("label", {}, "Title (optional)"), h("input", { name: "title", placeholder: "e.g. First semester examination" }),
    h("label", {}, "Device"), h("select", { name: "device_id" }, h("option", { value: "" }, "Any device"), (devices || []).map((d) => h("option", { value: d.id }, d.name))),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Schedule"), h("a", { class: "btn secondary", href: "#/sessions" }, "Cancel")),
  );
  show(h("h1", {}, "Schedule a session"), form);
}

async function viewSession(id) {
  const { data: se, error } = await sb.from("attendance_sessions")
    .select("*, courses(code, title), devices(name)").eq("id", id).single();
  if (error) throw error;
  const isExam = se.kind === "exam";
  let filter = sessionStorage.getItem("sessionFilter") || "all";
  let rows = [];

  const statsBox = h("div", { class: "stats" });
  const devicePanel = h("div", { class: "card" });
  const scanPanel = h("div", {});
  let devices = [], device = null, lastEventId = -1;
  const tabs = h("div", { class: "tabs" });
  const listBox = h("div", { class: "card" }, h("p", { class: "muted" }, "Loading…"));
  const updated = h("span", { class: "small muted" });

  const statusBadge = (r) => r.status === "absent" ? h("span", { class: "badge red" }, "absent")
    : r.status === "signed_in" ? h("span", { class: "badge green" }, isExam ? "in" : "present")
    : h("span", { class: "badge grey" }, "signed out");

  function draw() {
    const count = (st) => rows.filter((r) => r.status === st).length;
    const present = count("signed_in") + count("signed_out");
    statsBox.replaceChildren(
      h("div", { class: "stat" }, h("b", {}, rows.length), h("span", {}, "expected")),
      h("div", { class: "stat" }, h("b", {}, present), h("span", {}, "signed in")),
      h("div", { class: "stat" }, h("b", {}, isExam ? count("signed_out") : rows.filter((r) => r.signin_late).length), h("span", {}, isExam ? "signed out" : "late")),
      h("div", { class: "stat" }, h("b", {}, count("absent")), h("span", {}, "absent")),
    );
    const options = [["all", "All"], ["signed_in", isExam ? "In the hall" : "Present"], ...(isExam ? [["signed_out", "Signed out"]] : []), ["absent", "Absent"]];
    tabs.replaceChildren(...options.map(([key, label]) => h("button", { class: "small" + (filter === key ? " on" : ""), onclick: () => {
      filter = key; sessionStorage.setItem("sessionFilter", key); draw();
    } }, label)));
    const shown = rows.filter((r) => filter === "all" || r.status === filter || (filter === "signed_in" && !isExam && r.status !== "absent"));
    listBox.replaceChildren(shown.length ? h("ul", { class: "list" }, shown.map((r) => h("li", {},
      h("a", { class: "rowlink", href: `#/students/${r.student_id}` },
        avatar(r, r._url),
        h("div", { class: "grow" },
          h("div", { class: "title ellipsis" }, fullName(r)),
          h("div", { class: "small muted" }, r.matric_no,
            r.signed_in_at ? ` · in ${fmtTime(r.signed_in_at)}` : "",
            r.signed_out_at ? ` · out ${fmtTime(r.signed_out_at)} (${minutesBetween(r.signed_in_at, r.signed_out_at)} min)` : "")),
        h("div", { class: "row", style: "gap:0.3rem;flex-wrap:wrap;justify-content:flex-end" },
          r.signin_late ? h("span", { class: "badge amber" }, "late") : null,
          r.signout_early ? h("span", { class: "badge amber" }, "left early") : null,
          statusBadge(r))),
    ))) : h("p", { class: "muted" }, rows.length ? "Nobody in this list." : "No students are registered for this course yet."));
  }

  async function load() {
    const { data, error } = await sb.from("session_attendance").select("*").eq("session_id", id).order("surname");
    if (error) return fail(error);
    const url = await photoUrls(data.map((r) => r.photo_path));
    data.forEach((r) => (r._url = url(r.photo_path)));
    rows = data;
    updated.textContent = "Updated " + new Date().toLocaleTimeString("en-GB");
    draw();
  }

  // ---- the fingerprint device: status and controls
  async function loadDevice() {
    let q = sb.from("devices").select("id, name, active, last_seen_at, state");
    q = se.device_id ? q.eq("id", se.device_id) : q.eq("active", true).order("name");
    const { data } = await q;
    devices = data || [];
    const want = se.device_id || (device && device.id) || localStorage.getItem("lastDevice");
    device = devices.find((d) => d.id === want) || devices[0] || null;
    drawDevice();
  }

  function drawDevice() {
    const head = (extra) => h("div", { class: "row wrap" }, h("h2", { class: "grow", style: "margin:0" }, "Fingerprint device"), extra);
    if (!device) {
      setKids(devicePanel, head(null), h("p", { class: "muted" }, isAdmin() ? "No device registered. Add one under Admin → Devices." : "No device registered yet."));
      return;
    }
    const st = device.state || {};
    const online = isOnline(device);
    const running = online && st.mode === "attendance" && st.session_id === id;
    const elsewhere = online && st.mode === "attendance" && st.session_id !== id;
    const picker = !se.device_id && devices.length > 1 ? h("select", { style: "width:auto", onchange: (e) => {
      localStorage.setItem("lastDevice", e.target.value); device = devices.find((d) => d.id === e.target.value); drawDevice();
    } }, devices.map((d) => h("option", { value: d.id, selected: d.id === device.id }, d.name))) : null;
    const btn = (label, cmd, opts = {}) => h("button", { class: (opts.cls ?? "secondary") + " small", disabled: !online, onclick: async (e) => {
      if (opts.confirm && !confirm(opts.confirm)) return;
      await busy(e.target, async () => {
        const r = await sendCommand(device.id, cmd, cmd === "start_session" ? id : null, cmd === "start_session" ? 180000 : 25000);
        if (r.status === "done") toast(label + (r.result ? ": " + r.result : " - done"));
        else toast(label + ": " + (r.result || r.status), true);
        if (opts.after && r.status === "done") await opts.after(r);
        await loadDevice();
        await load();
      });
    } }, label);
    setKids(devicePanel, 
      head(picker),
      h("div", { class: "row wrap", style: "margin-top:0.5rem;gap:0.5rem" },
        h("span", { class: "badge " + (running ? "green" : online ? (elsewhere ? "amber" : "") : "grey") },
          running ? "taking attendance" : online ? (elsewhere ? "busy" : "ready") : "offline"),
        h("span", { class: "small muted" }, `${device.name} · ${deviceLine(device)}`)),
      !online ? h("div", { class: "notice warn" }, "Switch the device on and make sure it has Wi-Fi. It shows as ready here within a few seconds.") : null,
      elsewhere ? h("div", { class: "notice warn" }, `The device is taking attendance for ${st.course}. Starting here switches it to this session.`) : null,
      running && st.ended ? h("div", { class: "notice info" }, "Session ended on the device: scans are no longer accepted. Press Stop device to free it.") : null,
      running && (st.late_ok || st.early_next || st.pending_upload) ? h("div", { class: "small", style: "margin-top:0.5rem" },
        st.late_ok ? h("div", {}, "• Late sign-in is allowed.") : null,
        st.early_next ? h("div", {}, "• The next student who scans may sign out early.") : null,
        st.pending_upload ? h("div", {}, `• ${st.pending_upload} record(s) waiting to upload.`) : null) : null,
      h("div", { class: "actions" },
        !running && se.status !== "closed" ? btn("Start on device", "start_session", { cls: "" }) : null,
        running && !st.ended ? btn(st.late_ok ? "Block late sign-in" : "Allow late sign-in", st.late_ok ? "block_late" : "allow_late") : null,
        running && isExam && !st.ended ? btn("Allow one early sign-out", "allow_early_out") : null,
        running ? btn("Upload now", "sync") : null,
        running ? btn("Stop device", "stop", { confirm: "Stop taking attendance on the device? All records are kept, and you can start it again." }) : null,
        running && !st.ended ? btn("End session", "end_session", { cls: "danger",
          confirm: "End the session? The device will accept no more sign-ins or sign-outs.",
          after: async () => { await sb.from("attendance_sessions").update({ status: "closed" }).eq("id", id); } }) : null),
    );
  }

  // ---- live scan results (what the device's screen used to show)
  async function loadEvents() {
    const { data } = await sb.from("device_events").select("id, kind, matric, title, detail, device_time, created_at")
      .eq("session_id", id).order("id", { ascending: false }).limit(12);
    if (!data) return;
    const top = data[0] ? data[0].id : 0;
    if (top === lastEventId) return;
    const isNew = lastEventId >= 0 && top !== lastEventId;
    lastEventId = top;
    drawEvents(data, isNew);
  }

  function drawEvents(evs, isNew) {
    if (!evs.length) {
      setKids(scanPanel, h("div", { class: "card muted small" }, "Scan results appear here as students use the device."));
      return;
    }
    const who = (m) => rows.find((r) => r.matric_no === m);
    const when = (e) => e.device_time ? e.device_time.slice(11, 16) : fmtTime(e.created_at);
    const latest = evs[0], r = latest.matric && who(latest.matric);
    setKids(scanPanel, 
      h("div", { class: "scan-latest notice " + (EVENT_STYLE[latest.kind] || "info") + (isNew ? " flash" : "") },
        r ? avatar(r, r._url, true) : null,
        h("div", { class: "grow" },
          h("div", { class: "scan-title" }, latest.title || ""),
          r ? h("div", { class: "scan-name" }, fullName(r)) : null,
          r ? h("div", { class: "mono" }, r.matric_no) : latest.matric ? h("div", { class: "mono" }, latest.matric) : null,
          latest.detail ? h("div", {}, latest.detail) : null,
          h("div", { class: "small muted" }, "at " + when(latest)))),
      evs.length > 1 ? h("div", { class: "card" }, h("h2", { style: "margin-top:0" }, "Recent scans"),
        h("ul", { class: "list" }, evs.slice(1).map((e) => {
          const p = e.matric && who(e.matric);
          return h("li", {},
            h("span", { class: "badge " + ({ ok: "green", warn: "amber", err: "red" }[EVENT_STYLE[e.kind]] || "") }, when(e)),
            h("div", { class: "grow" }, h("div", { class: "title ellipsis" }, e.title || ""),
              h("div", { class: "small muted ellipsis" }, [p ? fullName(p) : e.matric, e.detail].filter(Boolean).join(" · "))));
        }))) : null,
    );
  }

  function exportCsv() {
    const head = ["Matric number", "Surname", "Other names", "Status", "Signed in", "Signed out", "Minutes", "Late sign-in", "Early sign-out"];
    const lines = rows.map((r) => [r.matric_no, r.surname, r.other_names, r.status.replace("_", " "),
      r.signed_in_at ? new Date(r.signed_in_at).toLocaleString("en-GB") : "",
      r.signed_out_at ? new Date(r.signed_out_at).toLocaleString("en-GB") : "",
      minutesBetween(r.signed_in_at, r.signed_out_at) ?? "", r.signin_late ? "yes" : "", r.signout_early ? "yes" : ""]);
    const title = [[`${se.courses.code} ${se.title || se.courses.title}`], [`${se.kind}, ${se.venue || ""}, ${new Date(se.starts_at).toLocaleString("en-GB")}`], []];
    const csv = [...title, head, ...lines].map((l) => l.map(csvCell).join(",")).join("\n");
    const date = new Date(se.starts_at).toISOString().slice(0, 10);
    download(`${se.courses.code.replace(/\s+/g, "")}_${se.kind}_${date}.csv`, "﻿" + csv);  // BOM so Excel reads UTF-8
  }

  show(
    h("div", { class: "card" },
      h("div", { class: "row wrap" },
        h("div", { class: "grow" },
          h("h1", { style: "margin-bottom:0.3rem" }, `${se.courses.code} · ${se.title || se.courses.title}`),
          h("div", { class: "muted" }, `${fmtDateTime(se.starts_at)} · ${se.duration_min} min · ${se.venue || "no venue"}`),
          h("div", { class: "small muted" }, `Device: ${se.devices?.name || "any"}`)),
        h("span", { class: "badge" }, se.kind),
        se.status === "closed" ? h("span", { class: "badge grey" }, "closed") : h("span", { class: "badge green" }, "open")),
      h("div", { class: "actions" },
        h("button", { class: "secondary small", onclick: exportCsv }, "Download CSV (Excel)"),
        se.status !== "closed" ? h("button", { class: "secondary small", onclick: async (e) => {
          if (!confirm("Close this session? Devices will no longer list it.")) return;
          await busy(e.target, async () => {
            const { error } = await sb.from("attendance_sessions").update({ status: "closed" }).eq("id", id);
            if (error) throw error;
            route();
          });
        } }, "Close session") : null,
        isAdmin() ? h("button", { class: "danger small", onclick: async (e) => {
          if (!confirm("Delete this session and all its attendance records?")) return;
          await busy(e.target, async () => {
            const { error } = await sb.from("attendance_sessions").delete().eq("id", id);
            if (error) throw error;
            location.hash = "#/sessions";
          });
        } }, "Delete") : null)),
    devicePanel, scanPanel,
    statsBox, h("div", { class: "row" }, tabs, h("span", { class: "right" }, updated)), listBox,
  );
  await load();
  await Promise.all([loadDevice(), loadEvents()]);
  // Live: each scan appears the moment the device reports it. The attendance
  // list follows when the device uploads the record (a second or two later).
  let listTimers = [];
  listen("device_events", `session_id=eq.${id}`, () => {
    loadEvents();
    listTimers.forEach(clearTimeout);
    listTimers = [1500, 4000].map((ms) => setTimeout(load, ms));
  }, "INSERT");
  let ticking = false;
  const fast = setInterval(async () => {          // device status (and back-up for scans): every 3 s
    if (ticking) return;
    ticking = true;
    try { await Promise.all([loadDevice(), loadEvents()]); } finally { ticking = false; }
  }, 3000);
  const slow = setInterval(load, 10000);         // attendance list back-up: every 10 s
  cleanups.push(() => { clearInterval(fast); clearInterval(slow); listTimers.forEach(clearTimeout); });
}

// ---------------------------------------------------------------- admin
async function viewAdmin() {
  if (!isAdmin()) { location.hash = "#/"; return; }
  const [{ data: staff, error }, { data: devices, error: e2 }] = await Promise.all([
    sb.from("profiles").select("id, full_name, email, role, created_at").order("created_at"),
    sb.from("devices").select("id, name, active, last_seen_at, created_at, state").order("name"),
  ]);
  if (error) throw error;
  if (e2) throw e2;

  const staffList = h("ul", { class: "list" }, staff.map((p) => {
    const sel = h("select", { style: "width:auto", onchange: async () => {
      if (p.id === state.profile.id && sel.value !== "admin" && !confirm("Remove your own admin access?")) { sel.value = p.role; return; }
      const { error } = await sb.rpc("admin_set_role", { p_user: p.id, p_role: sel.value });
      if (error) { sel.value = p.role; return fail(error); }
      p.role = sel.value;
      toast(`${p.email} is now ${sel.value}.`);
      if (p.id === state.profile.id) { await loadProfile(); route(); }
    } }, ["pending", "invigilator", "admin"].map((r) => h("option", { value: r, selected: p.role === r }, r)));
    return h("li", {},
      h("div", { class: "grow" },
        h("div", { class: "title ellipsis" }, p.full_name || p.email || p.id),
        h("div", { class: "small muted ellipsis" }, p.email || ""),
        p.role === "pending" ? h("span", { class: "badge amber" }, "waiting for approval") : null),
      sel);
  }));

  const tokenBox = h("div", {});
  const deviceForm = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    const { name } = formData(deviceForm);
    await busy(deviceForm.querySelector("button"), async () => {
      const { data: token, error } = await sb.rpc("admin_create_device", { p_name: name });
      if (error) throw error;
      deviceForm.reset();
      tokenBox.replaceChildren(h("div", { class: "notice ok" },
        h("b", {}, `Device “${name}” registered. Its secret token is:`),
        h("p", { class: "mono", style: "font-size:1.05rem" }, token),
        h("div", { class: "actions" }, h("button", { type: "button", class: "secondary small", onclick: async () => {
          try { await navigator.clipboard.writeText(token); toast("Copied."); } catch { toast("Select the token and copy it.", true); }
        } }, "Copy token")),
        h("p", { class: "small" }, "Put it in DEVICE_TOKEN in wifi_config.py on the device. It will NOT be shown again — if lost, register the device again.")));
      await refreshDevices();
    });
  } },
    h("div", { class: "row" }, h("input", { name: "name", required: true, placeholder: "Device name, e.g. Device 1 (LT1)", class: "grow" }), h("button", { type: "submit" }, "Register")));

  const deviceList = h("ul", { class: "list" });
  function drawDevices(list) {
    deviceList.replaceChildren(...(list.length ? list.map((d) => h("li", {},
      h("div", { class: "grow" },
        h("div", { class: "title" }, d.name),
        h("div", { class: "small muted" }, deviceLine(d))),
      h("span", { class: "badge " + (d.active ? "green" : "grey") }, d.active ? "active" : "disabled"),
      h("button", { class: "secondary small", onclick: async (e) => {
        await busy(e.target, async () => {
          const { error } = await sb.from("devices").update({ active: !d.active }).eq("id", d.id);
          if (error) throw error;
          await refreshDevices();
        });
      } }, d.active ? "Disable" : "Enable"),
    )) : [h("li", { class: "muted" }, "No devices yet.")]));
  }
  async function refreshDevices() {
    const { data, error } = await sb.from("devices").select("id, name, active, last_seen_at, created_at, state").order("name");
    if (error) return fail(error);
    drawDevices(data);
  }
  drawDevices(devices);

  show(
    h("h1", {}, "Admin"),
    h("div", { class: "card" },
      h("h2", { style: "margin-top:0" }, "Staff"),
      h("p", { class: "small muted" }, "New staff: add them in Supabase (Authentication → Users → Add user), then set their role here. “pending” users see nothing."),
      staffList),
    h("div", { class: "card" },
      h("h2", { style: "margin-top:0" }, "Devices"),
      deviceList, h("h2", {}, "Register a device"), deviceForm, tokenBox),
  );
}

// ---------------------------------------------------------------- start
sb.auth.onAuthStateChange((event, session) => {
  if (event === "PASSWORD_RECOVERY") state.recovering = true;
  const userChanged = state.session?.user?.id !== session?.user?.id;
  state.session = session;
  if (userChanged) state.profile = null;
  if (event === "SIGNED_OUT") { state.profile = null; location.hash = "#/"; }
  if (["INITIAL_SESSION", "SIGNED_IN", "SIGNED_OUT", "PASSWORD_RECOVERY"].includes(event) && (userChanged || event !== "SIGNED_IN")) {
    setTimeout(route, 0);  // don't call Supabase inside this callback (it can deadlock)
  }
});
window.addEventListener("hashchange", route);
