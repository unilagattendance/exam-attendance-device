-- 10. Keep-alive: Supabase pauses Free plan projects after a week with too
--     few database queries. A Vercel scheduled job (webapp/api/keep-alive.js,
--     see webapp/vercel.json) calls this a few times a day. It reads no data.
create function public.keep_alive() returns timestamptz
language sql stable security invoker set search_path = '' as $$ select now() $$;
revoke all on function public.keep_alive() from public;
grant execute on function public.keep_alive() to anon, authenticated;
