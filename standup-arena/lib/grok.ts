/**
 * Generation — Vercel AI SDK + xAI (Grok).
 *
 * Grok gives the tone-uncensored range the dial needs; swap the model via env
 * (`GROK_MODEL`). Generation only produces a candidate — nothing reaches the
 * public site until `lib/moderation.ts` clears it.
 */
import "server-only";
import { createXai } from "@ai-sdk/xai";
import { generateText } from "ai";
import { systemPromptFor, type HumorLevel } from "./humor-levels";

const xai = createXai({
  apiKey: process.env.XAI_API_KEY ?? "",
  // Optional override for a self-hosted / proxied OpenAI-compatible endpoint.
  ...(process.env.XAI_API_BASE ? { baseURL: process.env.XAI_API_BASE } : {}),
});

/** The model id we generated with — also the key for the "which model is funniest" board. */
export const GENERATION_MODEL = process.env.GROK_MODEL ?? "grok-4.3";

export interface GeneratedBit {
  content: string;
  topic: string;
  level: HumorLevel;
  model: string;
}

/**
 * Generate a single stand-up bit at the requested edginess level.
 * Throws if the model returns empty text.
 */
export async function generateBit(topic: string, level: HumorLevel): Promise<GeneratedBit> {
  const { text } = await generateText({
    model: xai(GENERATION_MODEL),
    system: systemPromptFor(level, topic),
    prompt: `Write the bit now. Topic: ${topic}.`,
    temperature: 0.9,
    maxTokens: 400,
  });

  const content = text.trim();
  if (!content) {
    throw new Error(`Grok returned an empty bit for topic="${topic}" level=${level}`);
  }

  return { content, topic, level, model: GENERATION_MODEL };
}

/**
 * Pick trending topics to write about when the `topics` table is empty.
 * Returns a deduped list of short topic strings.
 */
export async function suggestTopics(count = 5): Promise<string[]> {
  const { text } = await generateText({
    model: xai(GENERATION_MODEL),
    system:
      "You are a comedy writers' room producer. Return a newline-separated list of short, " +
      "punchy topics worth doing stand-up about today — current events, tech, culture, daily " +
      "life. No numbering, no commentary, one topic per line.",
    prompt: `Give me ${count} topics.`,
    temperature: 1.0,
    maxTokens: 200,
  });

  const seen = new Set<string>();
  for (const line of text.split("\n")) {
    const t = line.replace(/^[\s\d.)*-]+/, "").trim();
    if (t) seen.add(t);
  }
  return [...seen].slice(0, count);
}
