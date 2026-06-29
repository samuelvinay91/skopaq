import { NextResponse } from "next/server";
import { topBits } from "../../../lib/leaderboard";
import { getBitsByIds, modelLeaderboard } from "../../../lib/db";

export const dynamic = "force-dynamic";

/**
 * GET /api/leaderboard — top bits (Redis-ranked, Postgres-hydrated) + the model board.
 *
 * The bit ranking comes from the Redis ZSET (fast), then we hydrate the content
 * from Postgres in one query. The model board comes straight from the
 * `model_leaderboard` view.
 */
export async function GET() {
  try {
    const ranked = await topBits(20);
    const byId = await getBitsByIds(ranked.map((r) => r.bitId));

    const bits = ranked
      .map((r, i) => {
        const bit = byId.get(r.bitId);
        if (!bit) return null;
        return {
          rank: i + 1,
          id: bit.id,
          content: bit.content,
          topic: bit.topic,
          level: bit.level,
          model: bit.model,
          elo: Math.round(r.elo),
          wins: bit.wins,
          losses: bit.losses,
        };
      })
      .filter(Boolean);

    const models = await modelLeaderboard();

    return NextResponse.json({ bits, models });
  } catch (err) {
    return NextResponse.json(
      { error: "internal", message: err instanceof Error ? err.message : "unknown" },
      { status: 500 },
    );
  }
}
