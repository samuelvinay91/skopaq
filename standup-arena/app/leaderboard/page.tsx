"use client";

import { useEffect, useState } from "react";

interface RankedBit {
  rank: number;
  id: string;
  content: string;
  topic: string;
  level: number;
  model: string;
  elo: number;
  wins: number;
  losses: number;
}

interface ModelStanding {
  model: string;
  avg_elo: number;
  bit_count: number;
  wins: number;
  losses: number;
}

export default function LeaderboardPage() {
  const [bits, setBits] = useState<RankedBit[]>([]);
  const [models, setModels] = useState<ModelStanding[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>("");

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch("/api/leaderboard", { cache: "no-store" });
        if (!res.ok) throw new Error(`leaderboard ${res.status}`);
        const data = await res.json();
        setBits(data.bits ?? []);
        setModels(data.models ?? []);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load.");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  if (loading) {
    return <p className="py-20 text-center text-arena-muted">Tallying the votes…</p>;
  }

  if (error) {
    return <p className="py-20 text-center text-arena-accent">{error}</p>;
  }

  return (
    <div className="space-y-10">
      <section>
        <h1 className="text-2xl font-bold">Top Bits</h1>
        <p className="mt-1 text-sm text-arena-muted">Ranked by Elo. The crowd decides.</p>

        {bits.length === 0 ? (
          <p className="mt-6 text-arena-muted">No ranked bits yet — go vote in the arena.</p>
        ) : (
          <ol className="mt-5 space-y-3">
            {bits.map((b) => (
              <li
                key={b.id}
                className="flex gap-4 rounded-xl border border-arena-edge bg-arena-panel p-4"
              >
                <span className="w-8 shrink-0 text-center font-mono text-lg text-arena-accent">
                  {b.rank}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-[15px] leading-relaxed">{b.content}</p>
                  <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-arena-muted">
                    <span className="rounded bg-arena-edge px-2 py-0.5">{b.topic}</span>
                    <span>lvl {b.level}</span>
                    <span className="font-mono">{b.model}</span>
                    <span>
                      {b.wins}W / {b.losses}L
                    </span>
                  </div>
                </div>
                <span className="shrink-0 self-center font-mono text-lg font-bold">{b.elo}</span>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section>
        <h2 className="text-xl font-bold">Which model is funniest?</h2>
        <p className="mt-1 text-sm text-arena-muted">
          Average Elo across each model&apos;s published bits — a byproduct of the same votes.
        </p>

        {models.length === 0 ? (
          <p className="mt-6 text-arena-muted">Not enough data yet.</p>
        ) : (
          <table className="mt-5 w-full text-sm">
            <thead>
              <tr className="border-b border-arena-edge text-left text-arena-muted">
                <th className="py-2 font-normal">Model</th>
                <th className="py-2 text-right font-normal">Avg Elo</th>
                <th className="py-2 text-right font-normal">Bits</th>
                <th className="py-2 text-right font-normal">W/L</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model} className="border-b border-arena-edge/50">
                  <td className="py-2 font-mono">{m.model}</td>
                  <td className="py-2 text-right font-bold">{m.avg_elo}</td>
                  <td className="py-2 text-right text-arena-muted">{m.bit_count}</td>
                  <td className="py-2 text-right text-arena-muted">
                    {m.wins}/{m.losses}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
