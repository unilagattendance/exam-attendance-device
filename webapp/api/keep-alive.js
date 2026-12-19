// Vercel scheduled job (see vercel.json): runs a tiny database query a few
// times a day so the Supabase Free plan project is never paused for
// inactivity, even when nobody uses the app for weeks (e.g. between exam
// periods). It reads no data. Open /api/keep-alive in a browser to test it.
const SUPABASE_URL = "https://bajdrtscfhdzherpbskn.supabase.co";
const SUPABASE_KEY = "sb_publishable_vo4RvDFmhhmqxsUVCq4PUg_6u0kRBeT";   // public key, as in config.js

module.exports = async (req, res) => {
  try {
    const r = await fetch(SUPABASE_URL + "/rest/v1/rpc/keep_alive", {
      method: "POST",
      headers: { apikey: SUPABASE_KEY, "Content-Type": "application/json" },
      body: "{}",
    });
    const text = await r.text();
    res.setHeader("Cache-Control", "no-store");
    res.status(r.ok ? 200 : 502).json({ ok: r.ok, database_time: r.ok ? JSON.parse(text) : null, error: r.ok ? undefined : text.slice(0, 200) });
  } catch (e) {
    res.status(502).json({ ok: false, error: String(e).slice(0, 200) });
  }
};
