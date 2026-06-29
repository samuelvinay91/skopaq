import { NextResponse } from "next/server";
import { fetchMatchupPair } from "../../../lib/db";

export const dynamic = "force-dynamic";

/**
 * GET /api/matchup — serve a random pair of published bits to vote on.
 * Returns 503 until at least two bits have been published.
 */
export async function GET() {
  try {
    const pair = await fetchMatchupPair();
    if (!pair) {
      return NextResponse.json(
        { error: "not_enough_bits", message: "Need at least two published bits." },
        { status: 503 },
      );
    }

    const [a, b] = pair;
    return NextResponse.json({
      a: { id: a.id, content: a.content, topic: a.topic, level: a.level },
      b: { id: b.id, content: b.content, topic: b.topic, level: b.level },
    });
  } catch (err) {
    return NextResponse.json(
      { error: "internal", message: err instanceof Error ? err.message : "unknown" },
      { status: 500 },
    );
  }
}
