/**
 * Server-only Supabase client + persistence.
 *
 * Uses the service-role key, so this module MUST never be imported into client
 * code — `import "server-only"` enforces that at build time. Postgres is the
 * source of truth; the atomic Elo update lives in a SQL RPC (`apply_vote`) so two
 * concurrent votes can't clobber each other's score math.
 */
import "server-only";
import { createClient, type SupabaseClient } from "@supabase/supabase-js";

export const STARTING_ELO = 1200;

export type BitStatus = "pending" | "published" | "rejected";

export interface Bit {
  id: string;
  content: string;
  topic: string;
  level: number;
  model: string;
  status: BitStatus;
  elo: number;
  wins: number;
  losses: number;
  created_at: string;
}

let _client: SupabaseClient | null = null;

export function db(): SupabaseClient {
  if (!_client) {
    const url = process.env.SUPABASE_URL;
    const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
    if (!url || !key) {
      throw new Error("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set");
    }
    _client = createClient(url, key, {
      auth: { persistSession: false, autoRefreshToken: false },
    });
  }
  return _client;
}

/** Persist a moderated bit. `published` rows become eligible for matchups. */
export async function insertBit(input: {
  content: string;
  topic: string;
  level: number;
  model: string;
  status: BitStatus;
  moderation: unknown;
}): Promise<Bit> {
  const { data, error } = await db()
    .from("bits")
    .insert({
      content: input.content,
      topic: input.topic,
      level: input.level,
      model: input.model,
      status: input.status,
      moderation: input.moderation,
      elo: STARTING_ELO,
    })
    .select()
    .single();

  if (error) throw new Error(`insertBit failed: ${error.message}`);
  return data as Bit;
}

/**
 * Fetch a random pair of published bits to serve as a matchup.
 * Backed by the `random_matchup` SQL function so the sampling happens in-db.
 */
export async function fetchMatchupPair(): Promise<[Bit, Bit] | null> {
  const { data, error } = await db().rpc("random_matchup");
  if (error) throw new Error(`fetchMatchupPair failed: ${error.message}`);
  const rows = (data ?? []) as Bit[];
  if (rows.length < 2) return null;
  return [rows[0], rows[1]];
}

export interface VoteResult {
  winner_id: string;
  loser_id: string;
  winner_elo: number;
  loser_elo: number;
}

/**
 * Atomically record a pairwise vote and apply Elo to both bits.
 * All the score math + win/loss counters happen inside the `apply_vote` RPC under
 * a single transaction, so concurrent votes are serialized correctly.
 */
export async function applyVote(
  winnerId: string,
  loserId: string,
  voterId: string,
): Promise<VoteResult> {
  const { data, error } = await db()
    .rpc("apply_vote", {
      p_winner: winnerId,
      p_loser: loserId,
      p_voter: voterId,
    })
    .single();

  if (error) throw new Error(`applyVote failed: ${error.message}`);
  return data as VoteResult;
}

/** Hydrate bit rows by id (used to attach content to Redis-ranked ids). */
export async function getBitsByIds(ids: string[]): Promise<Map<string, Bit>> {
  if (ids.length === 0) return new Map();
  const { data, error } = await db().from("bits").select("*").in("id", ids);
  if (error) throw new Error(`getBitsByIds failed: ${error.message}`);
  return new Map((data as Bit[]).map((b) => [b.id, b]));
}

export interface ModelStanding {
  model: string;
  avg_elo: number;
  bit_count: number;
  wins: number;
  losses: number;
}

/** The "which model is funniest" board, from the `model_leaderboard` view. */
export async function modelLeaderboard(): Promise<ModelStanding[]> {
  const { data, error } = await db()
    .from("model_leaderboard")
    .select("*")
    .order("avg_elo", { ascending: false });
  if (error) throw new Error(`modelLeaderboard failed: ${error.message}`);
  return (data ?? []) as ModelStanding[];
}
