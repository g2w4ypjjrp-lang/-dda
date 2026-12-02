"use client";

// Ana sayfa maç listesi: her maç tek kartta — takımlar, skor tahmini, banko / tercih.
// Liste dakikada bir kendiliğinden yenilenir. Tahmini olmayan maç nedeniyle gösterilir (uydurulmaz).

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Star } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { dayLabel, fmtTime, trToday } from "@/lib/format";
import { Card, Empty, ErrorState, Skeleton, TeamCrest, cx } from "./ui";

export interface UpcomingItem {
  fixture_id: number;
  prediction_id: number;
  kickoff_at: string;
  kickoff_local: string;
  home: string;
  away: string;
  home_logo: string | null;
  away_logo: string | null;
  competition: { id: number; name: string; logo_url: string | null };
  reliability: "high" | "medium" | "low";
  one_x_two: { home: number; draw: number; away: number };
  favourite: { pick: "1" | "X" | "2"; probability: number };
  pick: { market: string; pick: string; label: string; probability: number };
  decision?: { play: boolean; verdict: "BANKO" | "ADAY" | "ELE"; candidate: string | null; banko: string; score: string; btts: string; first_half: string; second_half: string; total: string; result?: string; best_bet?: string; risk?: string };
}
export interface SkippedItem {
  fixture_id: number;
  kickoff_at: string;
  kickoff_local: string;
  home: string;
  away: string;
  competition: { id: number; name: string };
  reason: string;
}
export interface Upcoming {
  days: number;
  today: string;
  next_match_day: string | null;
  markets: string[];
  plan: string;
  items: UpcomingItem[];
  total: number;
  skipped?: SkippedItem[];
  disclaimer: string;
}


export function useUpcoming(days = 7, limit = 200) {
  return useQuery({
    queryKey: ["upcoming", days, limit],
    queryFn: () => api<Upcoming>(`/v1/predictions/upcoming?days=${days}&limit=${limit}`),
    refetchInterval: 60_000,
  });
}

/** Dakikada bir yeniden çizilir: geri sayım akar. */
function useNow(ms = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

function countdown(iso: string, now: number): string {
  const m = Math.round((new Date(iso).getTime() - now) / 60_000);
  if (m <= 0) return "başlıyor";
  if (m < 60) return `${m} dk sonra`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} sa ${m % 60} dk sonra`;
  return `${Math.floor(h / 24)} gün sonra`;
}

const localDay = (iso: string) => iso.slice(0, 10);

/** "Maç sonucu: 1" → "MS 1", "Karşılıklı gol: Var" → "KG Var". */
function short(label: string): string {
  return label.replace("Maç sonucu: ", "MS ").replace("Karşılıklı gol: ", "KG ");
}

type Kind = "banko" | "aday" | "tercih" | "yok";
interface Row {
  fixture_id: number;
  kickoff_at: string;
  day: string;
  league: string;
  home: string;
  away: string;
  home_logo: string | null;
  away_logo: string | null;
  score: [string, string] | null;
  kind: Kind;
  pick: string;
  note?: string;
}

function toRow(it: UpcomingItem): Row {
  const d = it.decision;
  const sc = d?.score && d.score.includes("-") ? (d.score.split("-") as [string, string]) : null;
  let kind: Kind = "yok";
  let pick = "Net tercih yok";
  if (d?.verdict === "BANKO" && d.banko !== "ELE") { kind = "banko"; pick = short(d.banko); }
  else if (d?.candidate) { kind = "aday"; pick = short(d.candidate); }
  else if (d?.best_bet && d.best_bet !== "ELE") { kind = "tercih"; pick = short(d.best_bet); }
  return {
    fixture_id: it.fixture_id, kickoff_at: it.kickoff_at, day: localDay(it.kickoff_local),
    league: it.competition.name, home: it.home, away: it.away, home_logo: it.home_logo, away_logo: it.away_logo,
    score: sc, kind, pick,
  };
}

function skipRow(it: SkippedItem): Row {
  return {
    fixture_id: it.fixture_id, kickoff_at: it.kickoff_at, day: localDay(it.kickoff_local),
    league: it.competition.name, home: it.home, away: it.away, home_logo: null, away_logo: null,
    score: null, kind: "yok", pick: "Tahmin yok", note: it.reason,
  };
}

const PILL: Record<Kind, { label: string; cls: string }> = {
  banko: { label: "BANKO", cls: "bg-teal-soft text-teal ring-1 ring-teal/30" },
  aday: { label: "ADAY", cls: "bg-amber-soft text-amber ring-1 ring-amber/30" },
  tercih: { label: "Tercih", cls: "bg-surface-3 text-text" },
  yok: { label: "", cls: "bg-surface-3 text-text-2" },
};

function MatchCard({ r, now }: { r: Row; now: number }) {
  const pill = PILL[r.kind];
  return (
    <Link
      href={`/maclar/${r.fixture_id}`}
      className={cx(
        "mi-card group block rounded-card border bg-surface p-4 shadow-card transition-colors hover:border-gold/50",
        r.kind === "banko" ? "border-teal/40" : "border-line",
      )}
    >
      <div className="flex items-center justify-between gap-2 text-[11.5px] text-text-2">
        <span className="truncate">{r.league}</span>
        <span className="num shrink-0">{fmtTime(r.kickoff_at)} · {countdown(r.kickoff_at, now)}</span>
      </div>
      <div className="mt-3 grid grid-cols-[1fr_auto_1fr] items-center gap-3">
        <div className="flex min-w-0 flex-col items-center gap-1.5 text-center">
          <TeamCrest name={r.home} logo={r.home_logo} size={34} />
          <span className="line-clamp-2 text-[13.5px] font-semibold leading-tight text-text">{r.home}</span>
        </div>
        <div className="text-center">
          <span className="sr-only">{r.score ? `Skor tahmini ${r.score[0]}-${r.score[1]}` : "Skor tahmini yok"}</span>
          {r.score ? (
            <span aria-hidden className="num mi-neon-num text-[30px] font-extrabold leading-none tracking-tight text-text">
              {r.score[0]}<span className="mx-1 text-text-2">-</span>{r.score[1]}
            </span>
          ) : (
            <span aria-hidden className="text-[20px] font-bold text-text-2">–</span>
          )}
        </div>
        <div className="flex min-w-0 flex-col items-center gap-1.5 text-center">
          <TeamCrest name={r.away} logo={r.away_logo} size={34} />
          <span className="line-clamp-2 text-[13.5px] font-semibold leading-tight text-text">{r.away}</span>
        </div>
      </div>
      <div className="mt-3 flex items-center justify-center gap-2">
        <span className={cx("inline-flex min-w-0 items-center gap-1.5 rounded-full px-3 py-1 text-[12.5px] font-semibold", pill.cls)}>
          {r.kind === "banko" && <Star className="size-3.5 shrink-0" aria-hidden />}
          {pill.label && <span>{pill.label}</span>}
          <span className="truncate">{r.pick}</span>
        </span>
      </div>
      {r.note && <p className="mt-2 text-center text-[12px] text-text-2">{r.note}</p>}
    </Link>
  );
}

const FILTERS = [
  { key: "all", label: "Tümü" },
  { key: "today", label: "Bugün" },
  { key: "tomorrow", label: "Yarın" },
  { key: "banko", label: "Sadece banko" },
] as const;
type Filter = (typeof FILTERS)[number]["key"];

/** Ana sayfa: her maç için skor tahmini ve banko / tercih; gün başlıklarıyla. */
export function MatchBoard() {
  const q = useUpcoming();
  const now = useNow();
  const [filter, setFilter] = useState<Filter>("all");
  const d = q.data;
  const all: Row[] = [...(d?.items ?? []).map(toRow), ...(d?.skipped ?? []).map(skipRow)]
    .sort((a, b) => a.kickoff_at.localeCompare(b.kickoff_at));
  const today = trToday();
  const tomorrow = trToday(1);
  const rows = all.filter((r) =>
    filter === "today" ? r.day === today : filter === "tomorrow" ? r.day === tomorrow : filter === "banko" ? r.kind === "banko" : true,
  );
  const bankos = all.filter((r) => r.kind === "banko").length;
  const days = [...new Set(rows.map((r) => r.day))];

  return (
    <section aria-labelledby="mac-listesi">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="mac-listesi" className="text-[19px] font-semibold tracking-tight sm:text-[22px]">Maçlar ve tahminler</h2>
          {d && (
            <p className="mt-0.5 text-[13px] text-text-2">
              {all.length} maç · <strong className="text-teal">{bankos} banko</strong> · önümüzdeki 7 gün
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filtre">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}
              className={cx("h-9 rounded-full px-3.5 text-[13px] font-medium sm:px-4", filter === f.key ? "bg-text text-bg" : "border border-line bg-surface text-text-2 hover:text-text")}>
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {q.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-36" />)}</div>
      ) : q.isError ? (
        <Card><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
      ) : rows.length === 0 ? (
        <Card>
          <Empty title={filter === "banko" ? "Şu an banko maç yok" : "Bu aralıkta maç yok"}>
            {filter === "banko"
              ? "Banko yalnızca maç sonucunda güçlü bir favori varsa verilir. Diğer maçlarda skor ve en güçlü tercih yazılır."
              : "Takip edilen liglerde bu aralıkta maç bulunmuyor ya da veri henüz gelmedi."}
          </Empty>
        </Card>
      ) : (
        <div className="space-y-6">
          {days.map((day) => (
            <div key={day}>
              <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-[0.12em] text-text-2">
                {day === today ? "Bugün" : day === tomorrow ? "Yarın" : dayLabel(day)}
              </h3>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {rows.filter((r) => r.day === day).map((r) => <MatchCard key={r.fixture_id} r={r} now={now} />)}
              </div>
            </div>
          ))}
        </div>
      )}

      <p className="mt-5 text-[12px] text-text-2">
        Banko yalnızca maç sonucundan ve güçlü favori varsa verilir; geçmiş testte yaklaşık 10'da 7'si tuttu. Diğer maçlarda en güçlü tercih yazılır.
        Hiçbir tahmin kesin değildir.{" "}
        <Link href="/performans" className="inline-flex items-center gap-1 font-medium text-gold hover:underline">Başarı oranı <ArrowRight className="size-3.5" aria-hidden /></Link>
      </p>
    </section>
  );
}
