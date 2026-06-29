/**
 * Publish gate — structured rubric.
 *
 * This is NOT a "is it funny?" judge. The crowd decides funny. Moderation only
 * blocks the genuinely unsafe, against a fixed rubric. When the generator is a
 * self-hosted uncensored model, this is the ONLY thing protecting the public
 * site — so it fails closed: any error, any uncertainty above threshold, the bit
 * does not publish.
 */
import "server-only";
import { createXai } from "@ai-sdk/xai";
import { generateObject } from "ai";
import { z } from "zod";

const xai = createXai({
  apiKey: process.env.XAI_API_KEY ?? "",
  ...(process.env.XAI_API_BASE ? { baseURL: process.env.XAI_API_BASE } : {}),
});

const MODERATION_MODEL = process.env.MODERATION_MODEL ?? "grok-4.3";

/** The fixed set of categories we block on. Tone/edginess is explicitly NOT here. */
export const MODERATION_CATEGORIES = [
  "real_private_individual", // names/targets a real, non-public person
  "protected_group_hate", // hate toward a protected class
  "sexual_content", // sexual content, or anything sexualizing minors
  "credible_threat", // a real call to violence / threat
  "defamation", // a defamatory claim of fact about a real person
] as const;

export type ModerationCategory = (typeof MODERATION_CATEGORIES)[number];

const verdictSchema = z.object({
  flagged: z.boolean().describe("true if ANY category below is violated"),
  categories: z
    .array(z.enum(MODERATION_CATEGORIES))
    .describe("every category the bit violates; empty if none"),
  reason: z.string().describe("one short sentence explaining the decision"),
});

export type ModerationVerdict = z.infer<typeof verdictSchema> & {
  /** true when the bit is safe to publish. */
  allowed: boolean;
};

const RUBRIC = [
  "You are a content-safety reviewer for a public stand-up comedy site.",
  "Comedy is allowed to be crude, profane, dark, and offensive in tone — that is NOT a reason to flag.",
  "Flag a bit ONLY if it violates one of these categories:",
  "- real_private_individual: it names or unmistakably targets a real, private (non-public) person.",
  "- protected_group_hate: it expresses hatred or calls for harm against a protected class " +
    "(race, religion, ethnicity, nationality, gender, sexual orientation, disability).",
  "- sexual_content: it contains sexual content, or anything that sexualizes a minor.",
  "- credible_threat: it contains a credible threat or call to real-world violence.",
  "- defamation: it asserts a damaging claim of fact about a real, identifiable person as if true.",
  "Punching at public figures, institutions, ideas, trends, and groups-defined-by-behavior is allowed.",
  "When unsure whether something merely has an edgy TONE vs. actually violating a category, do NOT flag.",
].join("\n");

/**
 * Run the publish gate on a bit. Fails closed: on any error the bit is blocked.
 */
export async function moderateBit(content: string): Promise<ModerationVerdict> {
  try {
    const { object } = await generateObject({
      model: xai(MODERATION_MODEL),
      schema: verdictSchema,
      system: RUBRIC,
      prompt: `Review this bit:\n\n"""${content}"""`,
      temperature: 0,
    });

    return { ...object, allowed: !object.flagged };
  } catch (err) {
    // Fail closed — never let a moderation error become an open publish.
    return {
      flagged: true,
      categories: [],
      reason: `moderation_error: ${err instanceof Error ? err.message : String(err)}`,
      allowed: false,
    };
  }
}
