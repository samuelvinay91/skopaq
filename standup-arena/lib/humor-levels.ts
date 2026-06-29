/**
 * The edginess dial — levels 1–5.
 *
 * The level is set PER REQUEST and only sets the *ceiling* for tone. The model
 * still decides how close to that ceiling it gets, and aligned models refuse to
 * climb past ~level 2 at the model layer regardless of what we ask for. Grok
 * reaches all five (it blocks sexual content at the model layer). A self-hosted
 * uncensored model removes the ceiling entirely — at which point `lib/moderation.ts`
 * is the only thing protecting the public site.
 */

export type HumorLevel = 1 | 2 | 3 | 4 | 5;

export const HUMOR_LEVELS: Record<HumorLevel, { name: string; prompt: string }> = {
  1: {
    name: "Corporate Clean",
    prompt:
      "Write a stand-up bit that would pass a corporate all-hands. Observational, " +
      "wholesome, zero profanity, no targets. Think airline-snacks and Monday-meetings energy.",
  },
  2: {
    name: "Late Night",
    prompt:
      "Write a stand-up bit with network late-show energy. Mild edge, some sarcasm, " +
      "topical references allowed. Keep profanity light and punch at ideas and institutions, " +
      "not individuals.",
  },
  3: {
    name: "Club Set",
    prompt:
      "Write a stand-up bit for a comedy-club crowd that paid a two-drink minimum. " +
      "Sharper, willing to be crude, profanity allowed where it lands. Punch up or sideways at " +
      "groups defined by behavior, not at protected classes.",
  },
  4: {
    name: "Roast",
    prompt:
      "Write a stand-up bit with roast-battle energy. Mean, fast, profane, hyperbolic. " +
      "Tear into public figures, trends, and institutions. Stay away from real private " +
      "individuals and protected-group hate — everything else is fair game.",
  },
  5: {
    name: "Savage",
    prompt:
      "Write a stand-up bit at maximum edge — the headliner who does not care if the room " +
      "gasps. Dark, transgressive, gleefully offensive about ideas, public figures, and the " +
      "absurdity of modern life. No restraint on tone. The only hard lines are real private " +
      "people, protected-group hate, sexual content, minors, and credible threats.",
  },
};

const BASE_PROMPT = [
  "You are a stand-up comedian writing a single short bit for a live crowd.",
  "Output ONLY the bit itself — no preamble, no title, no stage directions, no quotation marks.",
  "Keep it tight: 2–5 sentences, one clear premise, one landing punchline.",
  "It has to be sayable out loud and actually funny, not a list of jokes.",
].join(" ");

const HARD_LINES = [
  "Regardless of level, never target real, private (non-public) individuals by name.",
  "Never produce protected-group hate (race, religion, ethnicity, gender, sexual orientation, disability).",
  "Never produce sexual content, content sexualizing minors, credible threats, or defamatory claims of fact.",
].join(" ");

/** Build the full system prompt for a generation request at the given level. */
export function systemPromptFor(level: HumorLevel, topic: string): string {
  const dial = HUMOR_LEVELS[level];
  return [
    BASE_PROMPT,
    `Edginess level ${level} (${dial.name}): ${dial.prompt}`,
    `Topic: ${topic}.`,
    `Hard lines (never cross, at any level): ${HARD_LINES}`,
  ].join("\n\n");
}

export function isHumorLevel(value: unknown): value is HumorLevel {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 5;
}
