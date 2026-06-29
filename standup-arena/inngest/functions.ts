/**
 * Autonomy — Inngest (cron + durable steps).
 *
 * The pipeline is: cron -> pick topics -> (fan-out) generate -> moderate -> persist.
 * Each `step.run` is a durable checkpoint: if generation succeeds but moderation
 * throws, Inngest retries only moderation, not the whole pipeline. `concurrency`
 * caps how many bits we generate at once so we don't stampede the xAI API.
 *
 * This is the "autonomous" part: once the app is synced in the Inngest dashboard,
 * the cron fires on its own and the leaderboard fills without anyone pushing a button.
 */
import { inngest } from "./client";
import { generateBit, suggestTopics } from "../lib/grok";
import { moderateBit } from "../lib/moderation";
import { insertBit } from "../lib/db";
import { setBitScore } from "../lib/leaderboard";
import { STARTING_ELO } from "../lib/db";
import { db } from "../lib/db";
import type { HumorLevel } from "../lib/humor-levels";

/** How many bits to generate per cron tick. */
const BATCH_SIZE = Number(process.env.GENERATION_BATCH_SIZE ?? 4);

/** Default ceiling for autonomous generation. Bump via env for spicier batches. */
const DEFAULT_LEVEL = Number(process.env.GENERATION_LEVEL ?? 3) as HumorLevel;

/** Pull unused topics from the `topics` table, falling back to Grok's suggestions. */
async function pickTopics(count: number): Promise<string[]> {
  const { data } = await db()
    .from("topics")
    .select("text")
    .eq("used", false)
    .limit(count);

  const seeded = (data ?? []).map((r: { text: string }) => r.text);
  if (seeded.length >= count) return seeded.slice(0, count);

  // Top up with model-suggested trending topics.
  const suggested = await suggestTopics(count - seeded.length);
  return [...seeded, ...suggested].slice(0, count);
}

export const generateBits = inngest.createFunction(
  {
    id: "generate-bits",
    concurrency: { limit: Number(process.env.GENERATION_CONCURRENCY ?? 2) },
  },
  // Every 30 minutes. The cron is the heartbeat of the whole arena.
  { cron: process.env.GENERATION_CRON ?? "*/30 * * * *" },
  async ({ step }) => {
    const topics = await step.run("pick-topics", () => pickTopics(BATCH_SIZE));

    if (topics.length === 0) {
      return { generated: 0, published: 0, rejected: 0, note: "no topics" };
    }

    // Mark seeded topics used so we don't reuse them next tick.
    await step.run("mark-topics-used", async () => {
      await db().from("topics").update({ used: true }).in("text", topics);
    });

    const results = await Promise.all(
      topics.map((topic, i) =>
        // One durable sub-pipeline per topic. A failure on one topic doesn't
        // sink the batch — Inngest retries that topic's steps in isolation.
        (async () => {
          const generated = await step.run(`generate-${i}`, () =>
            generateBit(topic, DEFAULT_LEVEL),
          );

          const verdict = await step.run(`moderate-${i}`, () =>
            moderateBit(generated.content),
          );

          const bit = await step.run(`persist-${i}`, () =>
            insertBit({
              content: generated.content,
              topic: generated.topic,
              level: generated.level,
              model: generated.model,
              status: verdict.allowed ? "published" : "rejected",
              moderation: verdict,
            }),
          );

          // Only published bits enter the live leaderboard ZSET.
          if (verdict.allowed) {
            await step.run(`index-${i}`, () => setBitScore(bit.id, STARTING_ELO));
          }

          return { published: verdict.allowed };
        })(),
      ),
    );

    const published = results.filter((r) => r.published).length;
    return {
      generated: results.length,
      published,
      rejected: results.length - published,
    };
  },
);

export const functions = [generateBits];
