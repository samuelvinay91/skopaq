"use client";

import { useCallback, useEffect, useState } from "react";

interface Contender {
  id: string;
  content: string;
  topic: string;
  level: number;
}

interface Matchup {
  a: Contender;
  b: Contender;
}

type Phase = "loading" | "ready" | "voting" | "empty" | "error";

export default function ArenaPage() {
  const [matchup, setMatchup] = useState<Matchup | null>(null);
  const [phase, setPhase] = useState<Phase>("loading");
  const [picked, setPicked] = useState<string | null>(null);
  const [message, setMessage] = useState<string>("");

  const loadMatchup = useCallback(async () => {
    setPhase("loading");
    setPicked(null);
    setMessage("");
    try {
      const res = await fetch("/api/matchup", { cache: "no-store" });
      if (res.status === 503) {
        setPhase("empty");
        return;
      }
      if (!res.ok) throw new Error(`matchup ${res.status}`);
      setMatchup(await res.json());
      setPhase("ready");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Something broke.");
      setPhase("error");
    }
  }, []);

  useEffect(() => {
    loadMatchup();
  }, [loadMatchup]);

  async function vote(winnerId: string) {
    if (!matchup || phase === "voting") return;
    const loserId = winnerId === matchup.a.id ? matchup.b.id : matchup.a.id;
    setPicked(winnerId);
    setPhase("voting");
    try {
      const res = await fetch("/api/vote", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ winner: winnerId, loser: loserId }),
      });
      if (res.status === 429) {
        setMessage("Easy, heckler — you're voting too fast. Try again in a moment.");
        setPhase("ready");
        setPicked(null);
        return;
      }
      if (!res.ok) throw new Error(`vote ${res.status}`);
      // Brief beat so the pick registers, then next bout.
      setTimeout(loadMatchup, 600);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Vote failed.");
      setPhase("ready");
      setPicked(null);
    }
  }

  if (phase === "loading") {
    return <p className="py-20 text-center text-arena-muted">Pulling up the next bout…</p>;
  }

  if (phase === "empty") {
    return (
      <div className="py-20 text-center">
        <p className="text-lg">The stage is still warming up.</p>
        <p className="mt-2 text-sm text-arena-muted">
          The cron hasn&apos;t published two bits yet. Check back soon.
        </p>
        <button
          onClick={loadMatchup}
          className="mt-6 rounded-lg border border-arena-edge px-4 py-2 text-sm hover:border-arena-accent"
        >
          Refresh
        </button>
      </div>
    );
  }

  if (phase === "error") {
    return (
      <div className="py-20 text-center">
        <p className="text-lg">Bombed.</p>
        <p className="mt-2 text-sm text-arena-muted">{message}</p>
        <button
          onClick={loadMatchup}
          className="mt-6 rounded-lg border border-arena-edge px-4 py-2 text-sm hover:border-arena-accent"
        >
          Try again
        </button>
      </div>
    );
  }

  if (!matchup) return null;

  return (
    <div>
      <div className="mb-6 text-center">
        <h1 className="text-2xl font-bold">Which bit kills?</h1>
        <p className="mt-1 text-sm text-arena-muted">
          Tap the funnier one. Your vote moves the Elo.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        {[matchup.a, matchup.b].map((c) => (
          <BitCard
            key={c.id}
            contender={c}
            picked={picked === c.id}
            dimmed={picked !== null && picked !== c.id}
            disabled={phase === "voting"}
            onVote={() => vote(c.id)}
          />
        ))}
      </div>

      {message && <p className="mt-5 text-center text-sm text-arena-accent">{message}</p>}

      <div className="mt-8 text-center">
        <button
          onClick={loadMatchup}
          disabled={phase === "voting"}
          className="text-sm text-arena-muted hover:text-white disabled:opacity-40"
        >
          Skip this bout →
        </button>
      </div>
    </div>
  );
}

function BitCard({
  contender,
  picked,
  dimmed,
  disabled,
  onVote,
}: {
  contender: Contender;
  picked: boolean;
  dimmed: boolean;
  disabled: boolean;
  onVote: () => void;
}) {
  return (
    <button
      onClick={onVote}
      disabled={disabled}
      className={[
        "flex flex-col rounded-2xl border bg-arena-panel p-5 text-left transition",
        "min-h-[200px]",
        picked
          ? "border-arena-accent ring-2 ring-arena-accent/50"
          : "border-arena-edge hover:border-arena-accent2",
        dimmed ? "opacity-40" : "",
        disabled ? "cursor-default" : "cursor-pointer",
      ].join(" ")}
    >
      <div className="mb-3 flex items-center gap-2 text-[11px] uppercase tracking-wide text-arena-muted">
        <span className="rounded bg-arena-edge px-2 py-0.5">{contender.topic}</span>
        <span>lvl {contender.level}</span>
      </div>
      <p className="flex-1 text-[15px] leading-relaxed">{contender.content}</p>
      <span className="mt-4 text-sm font-semibold text-arena-accent2">
        {picked ? "Your pick ✓" : "This one's funnier"}
      </span>
    </button>
  );
}
