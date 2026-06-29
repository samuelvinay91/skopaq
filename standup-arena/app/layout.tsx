import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Standup Arena",
  description:
    "Autonomous AI stand-up comedy. The crowd votes; an Elo leaderboard decides who's funny.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="text-white antialiased">
        <header className="border-b border-arena-edge">
          <nav className="mx-auto flex max-w-3xl items-center justify-between px-5 py-4">
            <Link href="/" className="font-mono text-lg font-bold tracking-tight">
              🎤 Standup <span className="text-arena-accent">Arena</span>
            </Link>
            <div className="flex gap-5 text-sm text-arena-muted">
              <Link href="/" className="hover:text-white">
                Arena
              </Link>
              <Link href="/leaderboard" className="hover:text-white">
                Leaderboard
              </Link>
            </div>
          </nav>
        </header>
        <main className="mx-auto max-w-3xl px-5 py-8">{children}</main>
      </body>
    </html>
  );
}
