"use client";

// Ana sayfa maç listesi: her maç tek kartta — takımlar, skor tahmini, banko / tercih.
// Liste dakikada bir kendiliğinden yenilenir. Tahmini olmayan maç nedeniyle gösterilir (uydurulmaz).

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, Clock, Eye, EyeOff, Star } from "lucide-react";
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
  decision?: { play: boolean; verdict: "BANKO" | "ADAY" | "ELE"; candidate: string | null; banko: string; score: string; btts: string; first_half: string; second_half: string; total: string; result?: string; best_bet?: string; risk?: string; extras?: Extra[] };
}
/** Yarı seçimleri: modelin adil oranı ve yüzdesiz tutma sıklığı (yüksek oran = seyrek tutar). */
export interface Extra { label: string; odds: number; chance: string }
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
  extras: Extra[];
  btts: "VAR" | "YOK" | null;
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
    score: sc, extras: d?.extras ?? [], btts: d?.btts === "KG VAR" ? "VAR" : d?.btts === "KG YOK" ? "YOK" : null, kind, pick,
  };
}

function skipRow(it: SkippedItem): Row {
  return {
    fixture_id: it.fixture_id, kickoff_at: it.kickoff_at, day: localDay(it.kickoff_local),
    league: it.competition.name, home: it.home, away: it.away, home_logo: null, away_logo: null,
    score: null, extras: [], btts: null, kind: "yok", pick: "Tahmin yok", note: it.reason,
  };
}

const PILL: Record<Kind, { label: string; cls: string }> = {
  banko: { label: "BANKO", cls: "bg-teal-soft text-teal ring-1 ring-teal/30" },
  aday: { label: "ADAY", cls: "bg-amber-soft text-amber ring-1 ring-amber/30" },
  tercih: { label: "Tercih", cls: "bg-surface-3 text-text" },
  yok: { label: "", cls: "bg-surface-3 text-text-2" },
};

function Crest({ name, logo }: { name: string; logo: string | null }) {
  return (
    <span className="grid size-[68px] place-items-center rounded-2xl border border-line bg-surface-2 shadow-sm">
      <TeamCrest name={name} logo={logo} size={44} />
    </span>
  );
}

/** Maç kartı: kapalıyken takımlar + "Tahmini gör"; dokununca skor ve banko / tercih açılır. */
function MatchCard({ r, now }: { r: Row; now: number }) {
  const [open, setOpen] = useState(false);
  const pill = PILL[r.kind];
  const panel = `tahmin-${r.fixture_id}`;
  const day = r.day === trToday() ? "Bugün" : r.day === trToday(1) ? "Yarın" : dayLabel(r.day);
  const mins = (new Date(r.kickoff_at).getTime() - now) / 60_000;
  const soon = mins > 0 && mins <= 120;
  return (
    <article
      className={cx(
        "mi-card rise relative overflow-hidden rounded-[22px] border bg-surface p-4 shadow-card",
        r.kind === "banko" ? "mi-banko-glow border-teal/60" : "border-line",
      )}
    >
      {r.kind === "banko" && (
        <span className="absolute -right-9 top-3 rotate-45 bg-teal px-10 py-0.5 text-[10.5px] font-bold tracking-[0.12em] text-bg">BANKO</span>
      )}
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate rounded-xl bg-teal-soft px-3 py-1.5 text-[12.5px] font-medium text-teal">{r.league}</span>
        <span className={cx("num inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[12.5px]", soon ? "border-red/40 bg-red-soft font-semibold text-text" : "border-line bg-surface-2 text-text-2", r.kind === "banko" && "mr-7")}>
          {soon ? <span aria-hidden className="live-dot size-2 rounded-full bg-red" /> : <Clock className="size-3.5" aria-hidden />}
          {soon ? "Yakında" : day} {fmtTime(r.kickoff_at)}
        </span>
      </div>

      <div className="mt-4 grid grid-cols-[1fr_auto_1fr] items-start gap-2">
        <div className="flex min-w-0 flex-col items-center gap-2 text-center">
          <Crest name={r.home} logo={r.home_logo} />
          <span className="line-clamp-2 text-[14px] font-semibold leading-tight text-text">{r.home}</span>
        </div>
        <span aria-hidden className="mt-5 text-[26px] font-black italic tracking-tight text-text-2/70">VS</span>
        <div className="flex min-w-0 flex-col items-center gap-2 text-center">
          <Crest name={r.away} logo={r.away_logo} />
          <span className="line-clamp-2 text-[14px] font-semibold leading-tight text-text">{r.away}</span>
        </div>
      </div>

      {r.score ? (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panel}
          onClick={() => setOpen((v) => !v)}
          className={cx(
            "mt-4 flex w-full items-center gap-3 rounded-2xl border-l-4 px-4 py-3.5 text-left text-[14.5px] font-semibold transition-colors",
            open ? "border border-l-4 border-line border-l-gold bg-surface-2 text-text" : "mi-reveal border border-gold/40 border-l-gold bg-gold-soft text-text hover:bg-surface-2",
          )}
        >
          {open ? <EyeOff className="size-5 shrink-0 text-gold" aria-hidden /> : <Eye className="size-5 shrink-0 text-gold" aria-hidden />}
          <span className="flex-1">{open ? "Tahmini gizle" : "Tahmini gör"}</span>
          <ChevronDown className={cx("size-5 shrink-0 text-text-2 transition-transform", open && "rotate-180")} aria-hidden />
        </button>
      ) : (
        <div className="mt-4 rounded-2xl border border-line bg-surface-2 px-4 py-3 text-[13px] text-text-2">
          <strong className="text-text">Tahmin yok.</strong> {r.note ?? r.pick}
        </div>
      )}

      {r.score && open && (
        <div id={panel} className="rise mt-3 rounded-2xl border border-line bg-surface-2 p-4 text-center">
          <div className="text-[11.5px] font-medium uppercase tracking-[0.12em] text-text-2">Skor tahmini</div>
          <div className="num mi-neon-num mt-1 text-[40px] font-extrabold leading-none tracking-tight text-text">
            <span className="sr-only">Skor tahmini {r.score[0]}-{r.score[1]}</span>
            <span aria-hidden>{r.score[0]}<span className="mx-2 text-text-2">-</span>{r.score[1]}</span>
          </div>
          <div className="mt-3 flex justify-center">
            <span className={cx("inline-flex min-w-0 items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[13px] font-semibold", pill.cls)}>
              {r.kind === "banko" && <Star className="size-3.5 shrink-0" aria-hidden />}
              {pill.label && <span>{pill.label}</span>}
              <span className="truncate">{r.pick}</span>
            </span>
          </div>
          {r.btts && (
            <div className="mt-3 text-[13px] text-text-2">Karşılıklı gol: <strong className="text-text">KG {r.btts}</strong></div>
          )}
          {r.extras.length > 0 && (
            <div className="mt-4 text-left">
              <div className="mb-1.5 text-[11.5px] font-medium uppercase tracking-[0.12em] text-text-2">Yarı seçimleri</div>
              <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
                {r.extras.map((e) => (
                  <li key={e.label} className="flex items-center justify-between gap-3 px-3 py-2 text-[13px]">
                    <span className="font-semibold text-text">{e.label}</span>
                    <span className="flex items-center gap-2 text-right">
                      <span className="text-[12px] text-text-2">{e.chance}</span>
                      <span className="num rounded-lg bg-gold-soft px-2 py-0.5 font-bold text-text">{e.odds.toFixed(2)}</span>
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-1.5 text-[11.5px] text-text-2">Oran modelin adil oranıdır (bahis şirketi oranı değil). Yüksek oran = daha seyrek tutar.</p>
            </div>
          )}
          <Link href={`/maclar/${r.fixture_id}`} className="mt-3 inline-flex items-center gap-1 text-[13px] font-medium text-gold hover:underline">
            Ayrıntılı analiz <ArrowRight className="size-3.5" aria-hidden />
          </Link>
        </div>
      )}

      <div className="mt-3 flex items-center justify-between gap-2 border-t border-line pt-3 text-[12.5px]">
        {r.kind === "banko" ? (
          <span className="inline-flex items-center gap-1.5 rounded-xl bg-teal-soft px-2.5 py-1 font-semibold text-teal"><Star className="size-3.5" aria-hidden />Banko maç</span>
        ) : r.kind === "aday" ? (
          <span className="rounded-xl bg-amber-soft px-2.5 py-1 font-semibold text-amber">Aday</span>
        ) : (
          <span className="text-text-2">{r.score ? "Skor ve tercih" : ""}</span>
        )}
        {r.btts === "VAR" && <span className="rounded-xl bg-cobalt-soft px-2.5 py-1 font-semibold text-cobalt">KG Var</span>}
        <span className="num text-text-2">{countdown(r.kickoff_at, now)}</span>
      </div>
    </article>
  );
}

const FILTERS = [
  { key: "all", label: "Tümü" },
  { key: "today", label: "Bugün" },
  { key: "tomorrow", label: "Yarın" },
  { key: "banko", label: "Sadece banko" },
  { key: "kg", label: "KG Var" },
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
    filter === "today" ? r.day === today : filter === "tomorrow" ? r.day === tomorrow : filter === "banko" ? r.kind === "banko" : filter === "kg" ? r.btts === "VAR" : true,
  );
  const bankos = all.filter((r) => r.kind === "banko").length;
  const days = [...new Set(rows.map((r) => r.day))];

  return (
    <section aria-labelledby="mac-listesi">
      <h2 id="mac-listesi" className="text-[19px] font-semibold tracking-tight sm:text-[22px]">Maçlar ve tahminler</h2>
      {d && (
        <div className="mi-hero-band mt-3 grid grid-cols-3 overflow-hidden rounded-2xl border border-line text-center shadow-card">
          {[
            { v: all.filter((r) => r.day === today).length, l: "Bugün maç" },
            { v: all.length, l: "7 günde maç" },
            { v: bankos, l: "Banko", hl: true },
          ].map((x) => (
            <div key={x.l} className="px-2 py-3">
              <div className={cx("num text-[24px] font-extrabold leading-none", x.hl ? "text-teal" : "text-text")}>{x.v}</div>
              <div className="mt-1 text-[11.5px] font-medium text-text-2">{x.l}</div>
            </div>
          ))}
        </div>
      )}
      <div className="sticky top-16 z-20 -mx-4 mt-3 mb-4 bg-bg/90 px-4 py-2 backdrop-blur md:static md:mx-0 md:bg-transparent md:px-0 md:backdrop-blur-none">
        <div className="no-scrollbar flex gap-1.5 overflow-x-auto" role="group" aria-label="Filtre">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}
              className={cx("h-9 shrink-0 rounded-full px-4 text-[13px] font-medium", filter === f.key ? "bg-text text-bg shadow-sm" : "border border-line bg-surface text-text-2 hover:text-text")}>
              {f.key === "banko" && <Star className="mr-1 inline size-3.5 align-[-2px]" aria-hidden />}{f.label}
            </button>
          ))}
        </div>
      </div>

      {filter === "kg" && (
        <p className="mb-3 rounded-xl border border-line bg-surface px-3 py-2 text-[12.5px] text-text-2">
          KG Var tahminleri geçmiş testte yaklaşık <strong className="text-text">10 maçta 6</strong> tuttu (banko değildir).
        </p>
      )}
      {q.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-36" />)}</div>
      ) : q.isError ? (
        <Card><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
      ) : rows.length === 0 ? (
        <Card>
          <Empty title={filter === "banko" ? "Şu an banko maç yok" : filter === "kg" ? "Şu an KG Var maçı yok" : "Bu aralıkta maç yok"}>
            {filter === "banko"
              ? "Banko yalnızca maç sonucunda güçlü bir favori varsa verilir. Diğer maçlarda skor ve en güçlü tercih yazılır."
              : filter === "kg"
                ? "KG Var yalnızca iki takımın da gol atma eğilimi belirginse yazılır."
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
