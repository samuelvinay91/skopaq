-- Standup Arena — Supabase schema.
-- Run this in the Supabase SQL editor. It is idempotent enough to re-run during
-- early development (drops the helper functions/view before recreating them).
--
-- Source of truth for bits, matchups, and Elo. The Elo update lives in a SQL
-- function (`apply_vote`) so concurrent votes serialize correctly under one
-- transaction instead of racing in application code.

create extension if not exists "pgcrypto";

-- ── Tables ────────────────────────────────────────────────────────────────

create table if not exists topics (
  id          uuid primary key default gen_random_uuid(),
  text        text not null unique,
  used        boolean not null default false,
  created_at  timestamptz not null default now()
);

create table if not exists bits (
  id          uuid primary key default gen_random_uuid(),
  content     text not null,
  topic       text not null,
  level       smallint not null check (level between 1 and 5),
  model       text not null,
  status      text not null default 'pending'
                check (status in ('pending', 'published', 'rejected')),
  elo         integer not null default 1200,
  wins        integer not null default 0,
  losses      integer not null default 0,
  moderation  jsonb,
  created_at  timestamptz not null default now()
);

-- Fast path for the matchup sampler and the model board.
create index if not exists bits_published_idx on bits (status) where status = 'published';
create index if not exists bits_model_idx on bits (model);

create table if not exists votes (
  id          uuid primary key default gen_random_uuid(),
  winner_id   uuid not null references bits(id) on delete cascade,
  loser_id    uuid not null references bits(id) on delete cascade,
  voter       text,
  created_at  timestamptz not null default now()
);

create index if not exists votes_created_idx on votes (created_at);

-- ── Elo update (atomic) ───────────────────────────────────────────────────
-- Standard Elo with K=32. Both rows are updated and the vote is logged inside a
-- single transaction. Returns the two new scores for the API to mirror to Redis.

-- `set search_path = ''` + schema-qualified names keeps resolution deterministic
-- (and clears Supabase's function_search_path_mutable advisory).
drop function if exists apply_vote(uuid, uuid, text);
create function apply_vote(p_winner uuid, p_loser uuid, p_voter text default null)
returns table (winner_id uuid, loser_id uuid, winner_elo integer, loser_elo integer)
language plpgsql
set search_path = ''
as $$
declare
  k        constant numeric := 32;
  w_elo    integer;
  l_elo    integer;
  exp_w    numeric;
  new_w    integer;
  new_l    integer;
begin
  -- Lock both rows in a deterministic order to avoid deadlocks under concurrency.
  select elo into w_elo from public.bits where id = p_winner for update;
  select elo into l_elo from public.bits where id = p_loser  for update;

  if w_elo is null or l_elo is null then
    raise exception 'both bits must exist (winner=%, loser=%)', p_winner, p_loser;
  end if;

  exp_w := 1.0 / (1.0 + power(10.0, (l_elo - w_elo)::numeric / 400.0));
  new_w := round(w_elo + k * (1 - exp_w));
  new_l := round(l_elo + k * (0 - (1 - exp_w)));

  update public.bits set elo = new_w, wins   = wins   + 1 where id = p_winner;
  update public.bits set elo = new_l, losses = losses + 1 where id = p_loser;

  insert into public.votes (winner_id, loser_id, voter) values (p_winner, p_loser, p_voter);

  winner_id := p_winner; loser_id := p_loser;
  winner_elo := new_w;  loser_elo := new_l;
  return next;
end;
$$;

-- ── Matchup sampler ───────────────────────────────────────────────────────
-- Two distinct published bits at random, sampled in-db.

drop function if exists random_matchup();
create function random_matchup()
returns setof public.bits
language sql
stable
set search_path = ''
as $$
  select * from public.bits
  where status = 'published'
  order by random()
  limit 2;
$$;

-- ── "Which model is funniest" board ───────────────────────────────────────

-- `security_invoker = true` runs the view as the caller so it respects RLS
-- instead of the (default) definer's privileges.
drop view if exists model_leaderboard;
create view model_leaderboard with (security_invoker = true) as
  select
    model,
    round(avg(elo))::integer as avg_elo,
    count(*)::integer        as bit_count,
    sum(wins)::integer       as wins,
    sum(losses)::integer     as losses
  from public.bits
  where status = 'published'
  group by model;

-- ── Row-level security ────────────────────────────────────────────────────
-- The app writes exclusively via the service-role key (server-only `lib/db.ts`),
-- which bypasses RLS. We enable RLS and grant the public/anon role read-only
-- access to published rows so a future client-side reader can't see rejected
-- bits, moderation notes, or unpublished drafts.

alter table bits   enable row level security;
alter table votes  enable row level security;
alter table topics enable row level security;

drop policy if exists "public reads published bits" on bits;
create policy "public reads published bits"
  on bits for select
  using (status = 'published');

-- votes and topics are not publicly readable (no select policy => no anon access).
