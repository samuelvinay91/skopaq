import { NextRequest, NextResponse } from "next/server";
import { applyVote } from "../../../lib/db";
import { applyMatchupScores, checkVoteRateLimit } from "../../../lib/leaderboard";

export const dynamic = "force-dynamic";

/** Derive a stable-ish voter id for rate limiting (best-effort, not auth). */
function voterIdFrom(req: NextRequest): string {
  const fwd = req.headers.get("x-forwarded-for");
  const ip = fwd ? fwd.split(",")[0].trim() : "0.0.0.0";
  return ip || "0.0.0.0";
}

/**
 * POST /api/vote — record a pairwise vote.
 * Body: { winner: string, loser: string }
 *
 * Flow: rate-limit the voter -> atomic Elo update in Postgres (apply_vote RPC)
 * -> mirror both new scores into the Redis ZSET. Postgres is the source of truth;
 * if the Redis mirror write fails the vote still counted and a later read reconciles.
 */
export async function POST(req: NextRequest) {
  let body: { winner?: unknown; loser?: unknown };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "bad_json" }, { status: 400 });
  }

  const { winner, loser } = body;
  if (typeof winner !== "string" || typeof loser !== "string" || winner === loser) {
    return NextResponse.json(
      { error: "invalid_vote", message: "winner and loser must be distinct bit ids" },
      { status: 400 },
    );
  }

  const voter = voterIdFrom(req);

  const rl = await checkVoteRateLimit(voter);
  if (!rl.success) {
    return NextResponse.json(
      { error: "rate_limited", retryAt: rl.reset },
      { status: 429, headers: { "Retry-After": String(Math.ceil((rl.reset - Date.now()) / 1000)) } },
    );
  }

  try {
    const result = await applyVote(winner, loser, voter);

    // Mirror to Redis for the hot-path leaderboard. Non-fatal on failure.
    try {
      await applyMatchupScores(
        result.winner_id,
        result.winner_elo,
        result.loser_id,
        result.loser_elo,
      );
    } catch {
      // Source of truth already updated in Postgres; ZSET will reconcile on next write.
    }

    return NextResponse.json({
      winner: { id: result.winner_id, elo: result.winner_elo },
      loser: { id: result.loser_id, elo: result.loser_elo },
    });
  } catch (err) {
    return NextResponse.json(
      { error: "internal", message: err instanceof Error ? err.message : "unknown" },
      { status: 500 },
    );
  }
}
