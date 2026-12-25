-- Everything piano-sheet keeps: the songs, who is signed in, and a few small notes such as the Telegram link.
--
-- Nobody signs in to Supabase here. The website and the Mac that transcribes both send a long random key (APP_KEY)
-- in the x-app-key header, and every policy below asks for it. The database only knows the SHA-256 of that key:
--
--   insert into private.app_keys (mark) values ('<sha256 of APP_KEY, in hex>');

create schema private;
revoke all on schema private from public;
grant usage on schema private to anon;

create table private.app_keys (
  mark text primary key check (mark ~ '^[0-9a-f]{64}$'),
  created timestamptz not null default now()
);
alter table private.app_keys enable row level security;

create function private.is_app() returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from private.app_keys
    where mark = encode(sha256(convert_to(
      nullif(current_setting('request.headers', true), '')::json ->> 'x-app-key', 'UTF8')), 'hex')
  );
$$;
revoke execute on function private.is_app() from public;
grant execute on function private.is_app() to anon;


create table public.songs (
  id text primary key check (id ~ '^[0-9a-f]{12}$'),
  title text not null,
  artist text not null default '',
  url text,
  status text not null check (status in ('sending', 'waiting', 'working', 'ready', 'error')),
  step text not null default '',
  step_start timestamptz,
  step_seconds real not null default 0,
  error text,
  duration real,
  settings jsonb not null default '{}',
  lang text not null default 'en' check (lang in ('en', 'vi')),
  created timestamptz not null default now(),
  claimed timestamptz,
  tries smallint not null default 0,
  heard jsonb
);
comment on column public.songs.heard is 'What the models heard: notes, pedal, beat strength. Large, so leave it out of lists.';
create index songs_queue on public.songs (created) where status in ('waiting', 'working');

create table public.sessions (
  mark text primary key check (mark ~ '^[0-9a-f]{64}$'),
  email text not null,
  until timestamptz not null
);

create table public.notes (
  name text primary key,
  value jsonb not null,
  version integer not null default 1
);

alter table public.songs enable row level security;
alter table public.sessions enable row level security;
alter table public.notes enable row level security;
revoke all on public.songs, public.sessions, public.notes from anon, authenticated;
grant select, insert, update, delete on public.songs, public.sessions, public.notes to anon;

create policy "app only" on public.songs for all to anon
  using ((select private.is_app())) with check ((select private.is_app()));
create policy "app only" on public.sessions for all to anon
  using ((select private.is_app())) with check ((select private.is_app()));
create policy "app only" on public.notes for all to anon
  using ((select private.is_app())) with check ((select private.is_app()));


-- The Mac asks for the next song every few seconds. Asking is also how it says that it is awake.
-- A song whose Mac went quiet for two minutes goes back in the queue, three times at most.
create function public.take_song() returns table (id text, url text, lang text)
language plpgsql security invoker set search_path = ''
as $$
begin
  insert into public.notes as n (name, value)
  values ('worker', jsonb_build_object('seen', extract(epoch from now())))
  on conflict (name) do update set value = excluded.value
  where (n.value ->> 'seen')::float8 < extract(epoch from now()) - 20;

  update public.songs s set status = 'error', step = '', error = 'This was interrupted. Please transcribe it again.'
  where s.status = 'working' and s.tries >= 3 and s.claimed < now() - interval '2 minutes';

  return query
  update public.songs s
  set status = 'working', step = 'wait', step_start = now(), step_seconds = 0, claimed = now(), tries = s.tries + 1
  where s.id = (
    select q.id from public.songs q
    where q.status = 'waiting' or (q.status = 'working' and q.claimed < now() - interval '2 minutes')
    order by q.created
    limit 1
    for update skip locked)
  returning s.id, s.url, s.lang;
end;
$$;

-- Called while a song is being transcribed. False means that somebody deleted it, so the Mac can stop.
create function public.still_wanted(song text) returns boolean
language plpgsql security invoker set search_path = ''
as $$
begin
  insert into public.notes as n (name, value)
  values ('worker', jsonb_build_object('seen', extract(epoch from now())))
  on conflict (name) do update set value = excluded.value;

  update public.songs s set claimed = now() where s.id = song and s.status = 'working';
  return found;
end;
$$;

revoke execute on function public.take_song(), public.still_wanted(text) from public, authenticated;
grant execute on function public.take_song(), public.still_wanted(text) to anon;


-- Audio files live in a private bucket: <song>/audio.mp3, and <song>/upload until the Mac has read it.
insert into storage.buckets (id, name, public, file_size_limit) values ('songs', 'songs', false, 52428800);

create policy "app reads songs" on storage.objects for select to anon
  using (bucket_id = 'songs' and (select private.is_app()));
create policy "app adds songs" on storage.objects for insert to anon
  with check (bucket_id = 'songs' and (select private.is_app()));
create policy "app replaces songs" on storage.objects for update to anon
  using (bucket_id = 'songs' and (select private.is_app())) with check (bucket_id = 'songs' and (select private.is_app()));
create policy "app deletes songs" on storage.objects for delete to anon
  using (bucket_id = 'songs' and (select private.is_app()));
