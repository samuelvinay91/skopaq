/**
 * Hot path — Upstash Redis.
 *
 * Two jobs:
 *   1. A sorted-set leaderboard (`arena:leaderboard`) so the top board reads in
 *      O(log n) without touching Postgres on every request. Postgres remains the
 *      source of truth (atomic Elo RPC); Redis mirrors it for reads.
 *   2. A per-voter sliding-window rate limiter for the vote endpoint.
 */
import "server-only";
import { Redis } from "@upstash/redis";
import { Ratelimit } from "@upstash/ratelimit";

// Lazily constructed so importing this module (e.g. during `next build`) doesn't
// require Redis env to be present — it's only needed when a request actually runs.
let _redis: Redis | null = null;
export function redis(): Redis {
  if (!_redis) _redis = Redis.fromEnv();
  return _redis;
}

const LEADERBOARD_KEY = "arena:leaderboard";

/** Upsert a bit's Elo into the Redis ZSET mirror. */
export async function setBitScore(bitId: string, elo: number): Promise<void> {
  await redis().zadd(LEADERBOARD_KEY, { score: elo, member: bitId });
}

/** Apply both sides of a settled matchup to the ZSET mirror in one round trip. */
export async function applyMatchupScores(
  winnerId: string,
  winnerElo: number,
  loserId: string,
  loserElo: number,
): Promise<void> {
  await redis().zadd(
    LEADERBOARD_KEY,
    { score: winnerElo, member: winnerId },
    { score: loserElo, member: loserId },
  );
}

export interface RankedBit {
  bitId: string;
  elo: number;
}

/** Top N bits by Elo, highest first, straight from Redis. */
export async function topBits(limit = 20): Promise<RankedBit[]> {
  // rev: highest score first; withScores returns [member, score, member, score, ...]
  const raw = (await redis().zrange(LEADERBOARD_KEY, 0, limit - 1, {
    rev: true,
    withScores: true,
  })) as (string | number)[];

  const out: RankedBit[] = [];
  for (let i = 0; i < raw.length; i += 2) {
    out.push({ bitId: String(raw[i]), elo: Number(raw[i + 1]) });
  }
  return out;
}

/**
 * Vote rate limiter — 30 votes / minute per voter, sliding window.
 * Lazily constructed so importing this module doesn't require Redis env at build.
 */
let _limiter: Ratelimit | null = null;
function voteLimiter(): Ratelimit {
  if (!_limiter) {
    _limiter = new Ratelimit({
      redis: redis(),
      limiter: Ratelimit.slidingWindow(30, "60 s"),
      prefix: "arena:rl:vote",
      analytics: false,
    });
  }
  return _limiter;
}

/** Returns whether this voter may cast a vote right now. */
export async function checkVoteRateLimit(voterId: string): Promise<{
  success: boolean;
  remaining: number;
  reset: number;
}> {
  const { success, remaining, reset } = await voteLimiter().limit(voterId);
  return { success, remaining, reset };
}
