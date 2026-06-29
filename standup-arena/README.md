# Standup Arena

Autonomous AI stand-up comedy. A cron pipeline generates bits with Grok across a
controllable edginess dial, gates them through moderation, and serves them as
head-to-head matchups where the crowd's votes drive an Elo leaderboard — including
a "which model is funniest" board as a byproduct.

> **Note:** This app lives in a subdirectory of the `skopaq` repo. All paths below
> are relative to `standup-arena/`. Run every command from inside this directory.

## Stack

| Layer | Choice | Why |
|---|---|---|
| App | Next.js 15 (App Router) on Vercel | native, one deploy |
| Generation | Vercel AI SDK + xAI (Grok) | tone-uncensored range; swap model via env |
| Autonomy | Inngest (cron + durable steps) | retries, fan-out, concurrency cap, no fn timeout |
| Store | Supabase Postgres | bits, matchups, atomic Elo (RPC), audit |
| Hot path | Upstash Redis | sorted-set leaderboard + vote rate limit |

No GPU infra — this runs on Grok's API. The only services to provision are an
xAI key, an Upstash Redis, and an Inngest account.

## The edginess dial

`lib/humor-levels.ts` maps levels 1–5 (Corporate Clean → Savage) to system-prompt
blocks. Level is set **per request**; the model only sets the ceiling. Grok reaches
all five (it blocks sexual content at the model layer). Aligned models top out
around level 2. A self-hosted uncensored model removes the ceiling — at which point
`lib/moderation.ts` is the only thing protecting the public site, so the gate
**fails closed**: any error or uncertainty blocks the publish.

## File map

```
lib/humor-levels.ts          the 1–5 dial (system prompts)
lib/grok.ts                  generation (AI SDK xAI) + topic suggestion
lib/moderation.ts            publish gate (structured rubric, fails closed)
lib/leaderboard.ts           Redis ZSET + rate limiter
lib/db.ts                    server-only Supabase client + persistence
inngest/functions.ts         cron -> generate -> moderate -> persist (durable)
inngest/client.ts            Inngest client
app/api/inngest/route.ts     Inngest serve endpoint
app/api/matchup/route.ts     serve a pair to vote on
app/api/vote/route.ts        pairwise vote (rate limit + atomic Elo + Redis)
app/api/leaderboard/route.ts top bits + model board
app/page.tsx                 the arena (head-to-head voting screen)
app/leaderboard/page.tsx     leaderboard + "which model is funniest" board
supabase/schema.sql          tables, Elo RPC, matchup sampler, RLS, model view
supabase/seed.sql            optional day-one topics
```

## Deploy

1. `npm install`
2. Create a Supabase project; run `supabase/schema.sql` in its SQL editor.
   (Optionally also run `supabase/seed.sql`.)
3. Create an Upstash Redis DB; copy the REST URL + token.
4. Get an xAI API key; create an Inngest account.
5. Fill `.env` from `.env.example` (or `.env.local` for local dev).
6. Push to GitHub, import into Vercel, add the same env vars. Set the Vercel
   **Root Directory** to `standup-arena`.
7. In the Inngest dashboard, add your app and sync `https://<your-app>/api/inngest`.
   The cron starts firing on its own — that's the "autonomous" part.

## Two gates, on purpose

The AI never decides what's funny — the crowd does. Moderation only blocks the
genuinely unsafe (real private people, protected-group hate, sexual/minor content,
threats, defamation). Everything else competes, and low-Elo bits sink. That sidesteps
the known trap: AI judges optimize for what models find funny, not what people do.

## How a vote settles

1. `POST /api/vote { winner, loser }` → per-voter rate limit (Redis sliding window).
2. `apply_vote(winner, loser, voter)` RPC updates **both** Elos + win/loss counters
   and logs the vote inside one Postgres transaction (K=32). Concurrent votes
   serialize on `SELECT … FOR UPDATE`, so the score math can't race.
3. The two new scores mirror into the Redis ZSET for the hot-path leaderboard.
   Postgres stays the source of truth; a failed mirror write reconciles on the
   next vote.
