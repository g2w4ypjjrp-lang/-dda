"use client";

// Sıradaki maçlar ve her maçın en olası seçimi (sunucu, paketin açtığı piyasalardan hesaplar).
// Bugün başlamamış maç kalmadıysa boş sayfa yerine sıradaki maç günü gösterilir. Liste dakikada bir
// kendiliğinden yenilenir; geri sayım canlı akar. Olasılıklar modelin olasılığıdır, oran değildir.

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Flame, List, Radio } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { dayLabel, fmtTime, pct } from "@/lib/format";
import { Badge, Card, Empty, ErrorState, ProbBar, Skeleton, TeamCrest, cx } from "./ui";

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

const REL = { high: { tone: "teal", label: "Güvenilirlik yüksek" }, medium: { tone: "cobalt", label: "Güvenilirlik orta" }, low: { tone: "neutral", label: "Güvenilirlik düşük" } } as const;
const REL_W = { high: 1, medium: 0.95, low: 0.85 } as const;
const VERDICT_RANK = { BANKO: 2, ADAY: 1, ELE: 0 } as const;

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

function PickCard({ it, now }: { it: UpcomingItem; now: number }) {
  const day = localDay(it.kickoff_local);
  return (
    <Link href={`/maclar/${it.fixture_id}`} className="mi-card rise group flex flex-col rounded-card border border-line bg-surface p-4 shadow-card">
      <div className="flex items-center justify-between gap-2 text-[11.5px] text-muted">
        <span className="truncate">{it.competition.name}</span>
        <span className="num shrink-0">{dayLabel(day)} · {fmtTime(it.kickoff_at)}</span>
      </div>
      <div className="mt-3 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
        <div className="flex min-w-0 flex-col items-center gap-1.5 text-center">
          <TeamCrest name={it.home} logo={it.home_logo} size={34} />
          <span className="line-clamp-2 text-[13px] font-medium leading-tight text-text">{it.home}</span>
        </div>
        <span className="text-[11px] font-medium text-muted">vs</span>
        <div className="flex min-w-0 flex-col items-center gap-1.5 text-center">
          <TeamCrest name={it.away} logo={it.away_logo} size={34} />
          <span className="line-clamp-2 text-[13px] font-medium leading-tight text-text">{it.away}</span>
        </div>
      </div>
      {it.decision ? (
        <div className="mt-4 rounded-ctl border border-line bg-bg-elevated px-3 py-2.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium uppercase tracking-[0.12em] text-text-2">Banko</span>
            <span className={cx("rounded px-2 py-0.5 text-[11.5px] font-bold", it.decision.verdict === "BANKO" ? "bg-teal-soft text-teal" : it.decision.verdict === "ADAY" ? "bg-amber-soft text-amber" : "bg-surface-3 text-text-2")}>{it.decision.verdict}</span>
          </div>
          <div className={cx("mt-1 text-[17px] font-bold leading-tight", it.decision.banko === "ELE" && !it.decision.candidate ? "text-muted" : "mi-neon-num text-gold")}>
            {it.decision.banko !== "ELE" ? it.decision.banko : it.decision.candidate ? `Aday: ${it.decision.candidate}` : "ELE"}
          </div>
          <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[12px]">
            <dt className="text-text-2">Skor</dt><dd className="num text-right font-semibold text-text">{it.decision.score}</dd>
            <dt className="text-text-2">KG</dt><dd className="text-right font-semibold text-text">{it.decision.btts}</dd>
            <dt className="text-text-2">Toplam gol</dt><dd className="text-right font-semibold text-text">{it.decision.total}</dd>
            <dt className="text-text-2">İY / 2Y</dt><dd className="text-right font-semibold text-text">{it.decision.first_half === "ELE" && it.decision.second_half === "ELE" ? "ELE" : `${it.decision.first_half} · ${it.decision.second_half}`}</dd>
          </dl>
        </div>
      ) : (
        <>
          <div className="mt-4 rounded-ctl border border-line bg-bg-elevated px-3 py-2.5 text-center">
            <div className="text-[11px] font-medium uppercase tracking-[0.12em] text-text-2">En olası seçim</div>
            <div className="mi-neon-num num mt-0.5 text-[30px] font-bold leading-none text-gold">{pct(it.pick.probability)}</div>
            <div className="mt-1 text-[13px] font-semibold text-text">{it.pick.label}</div>
          </div>
          <div className="mt-3"><ProbBar p={it.one_x_two} size="sm" /></div>
        </>
      )}
      <div className="mt-3 flex items-center justify-between gap-2 text-[11.5px]">
        <Badge tone={REL[it.reliability].tone}>{REL[it.reliability].label}</Badge>
        <span className="num text-text-2">{countdown(it.kickoff_at, now)}</span>
      </div>
    </Link>
  );
}

/** Banko varsa banko; yoksa aday; yoksa en güçlü tercih (banko diye etiketlenmez). */
function pickText(it: UpcomingItem): { text: string; kind: "banko" | "aday" | "tercih" | "yok" } {
  const d = it.decision;
  if (!d) return { text: it.pick.label, kind: "tercih" };
  if (d.verdict === "BANKO") return { text: d.banko, kind: "banko" };
  if (d.candidate) return { text: d.candidate, kind: "aday" };
  if (d.best_bet && d.best_bet !== "ELE") return { text: d.best_bet, kind: "tercih" };
  return { text: "Net tercih yok", kind: "yok" };
}

/** Her maç tek satır: skor tahmini + banko / tercih. Tahmini olmayan maç da nedeniyle listelenir. */
function AllMatchesTable({ items, skipped, basic }: { items: UpcomingItem[]; skipped: SkippedItem[]; basic: boolean }) {
  type Row = { kind: "pred"; it: UpcomingItem } | { kind: "skip"; it: SkippedItem };
  const rows: Row[] = [
    ...items.map((it) => ({ kind: "pred" as const, it })),
    ...skipped.map((it) => ({ kind: "skip" as const, it })),
  ].sort((a, b) => a.it.kickoff_at.localeCompare(b.it.kickoff_at));
  let lastDay = "";
  const bankos = items.filter((i) => i.decision?.verdict === "BANKO").length;
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3 text-[12.5px] text-text-2">
        <span><strong className="text-text">{rows.length}</strong> maç · <strong className="text-text">{items.length}</strong> tahmin · <strong className="text-gold">{bankos}</strong> banko</span>
        <span>Banko yalnızca maç sonucundan ve yeterince güçlüyse verilir; diğer maçlarda en güçlü tercih yazılır.</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-[13px]">
          <thead>
            <tr className="text-left text-[11.5px] uppercase tracking-[0.08em] text-text-2">
              <th className="px-4 py-2 font-medium">Saat</th>
              <th className="px-2 py-2 font-medium">Maç</th>
              <th className="px-2 py-2 font-medium">Skor</th>
              <th className="px-2 py-2 font-medium">Banko / tercih</th>
              <th className="px-4 py-2 text-right font-medium">Karar</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const day = localDay(r.it.kickoff_local);
              const head = day !== lastDay;
              lastDay = day;
              const match = (
                <Link href={`/maclar/${r.it.fixture_id}`} className="hover:underline">
                  <span className="font-medium text-text">{r.it.home} – {r.it.away}</span>
                  <span className="block text-[11.5px] text-muted">{r.it.competition.name}</span>
                </Link>
              );
              const p = r.kind === "pred" ? pickText(r.it) : null;
              return (
                <FragmentRow key={`${r.kind}-${r.it.fixture_id}`} head={head ? dayLabel(day) : null}>
                  <td className="num px-4 py-2.5 align-top text-text-2">{fmtTime(r.it.kickoff_at)}</td>
                  <td className="px-2 py-2.5 align-top">{match}</td>
                  {r.kind === "pred" ? (
                    <>
                      <td className="num px-2 py-2.5 align-top text-[15px] font-bold text-text">
                        {r.it.decision ? r.it.decision.score : <span className="text-[12px] font-normal text-muted">{basic ? "PRO paket" : "—"}</span>}
                      </td>
                      <td className={cx("px-2 py-2.5 align-top font-semibold", p!.kind === "banko" ? "mi-neon-num text-gold" : p!.kind === "yok" ? "text-muted" : "text-text")}>
                        {p!.kind === "aday" ? `Aday: ${p!.text}` : p!.kind === "tercih" ? `Tercih: ${p!.text}` : p!.text}
                      </td>
                      <td className="px-4 py-2.5 text-right align-top">
                        <span className={cx("rounded px-2 py-0.5 text-[11.5px] font-bold", r.it.decision?.verdict === "BANKO" ? "bg-teal-soft text-teal" : r.it.decision?.verdict === "ADAY" ? "bg-amber-soft text-amber" : "bg-surface-3 text-text-2")}>
                          {r.it.decision?.verdict ?? "—"}
                        </span>
                      </td>
                    </>
                  ) : (
                    <>
                      <td className="px-2 py-2.5 align-top text-muted">—</td>
                      <td className="px-2 py-2.5 align-top text-[12px] text-text-2">Tahmin yok: {r.it.reason}</td>
                      <td className="px-4 py-2.5 text-right align-top"><span className="rounded bg-surface-3 px-2 py-0.5 text-[11.5px] font-bold text-text-2">ELE</span></td>
                    </>
                  )}
                </FragmentRow>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function FragmentRow({ head, children }: { head: string | null; children: React.ReactNode }) {
  return (
    <>
      {head && (
        <tr className="border-t border-line bg-bg-elevated">
          <th colSpan={5} scope="colgroup" className="px-4 py-1.5 text-left text-[11.5px] font-semibold uppercase tracking-[0.1em] text-text-2">{head}</th>
        </tr>
      )}
      <tr className="border-t border-line">{children}</tr>
    </>
  );
}

/** Ana sayfa: sıradaki maçlar ve en güçlü seçimler. */
export function UpcomingPicks() {
  const q = useUpcoming();
  const now = useNow();
  const [mode, setMode] = useState<"soon" | "strong" | "all">("all");
  const d = q.data;
  const items = d?.items ?? [];
  const todayLeft = items.filter((i) => localDay(i.kickoff_local) === d?.today).length;
  const shown = mode === "soon"
    ? items.slice(0, 9)
    : [...items].sort((a, b) => VERDICT_RANK[b.decision?.verdict ?? "ELE"] - VERDICT_RANK[a.decision?.verdict ?? "ELE"] || b.pick.probability * REL_W[b.reliability] - a.pick.probability * REL_W[a.reliability]).slice(0, 9);
  const basic = d && !d.markets.includes("total");

  return (
    <section className="mb-8" aria-labelledby="sirdaki-baslik">
      <div className="mi-neon-line mb-5 rounded-full" aria-hidden />
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="eyebrow mb-1.5 flex items-center gap-2">
            <span className="relative flex size-2" aria-hidden>
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-teal opacity-60" />
              <span className="relative inline-flex size-2 rounded-full bg-teal" />
            </span>
            Canlı güncellenir
          </div>
          <h2 id="sirdaki-baslik" className="text-[24px] font-semibold tracking-tight">
            {!d ? "Sıradaki maçlar" : todayLeft > 0 ? `Bugün ${todayLeft} maç · sıradaki tahminler` : "Sıradaki maçların tahminleri"}
          </h2>
          {mode === "strong" && (
            <p className="mt-1 text-[13px] text-text-2">Modelin en yüksek olasılık verdiği seçimler. Hiçbir maç kesin (banko) değildir; yüzde ne kadar yüksekse o kadar olası.</p>
          )}
          {d && todayLeft === 0 && d.next_match_day && (
            <p className="mt-1 text-[13px] text-text-2">
              Bugün başlamamış maç kalmadı. Sıradaki maç günü: <strong className="text-text">{dayLabel(d.next_match_day)}</strong>.
            </p>
          )}
        </div>
        <div className="flex gap-1.5" role="tablist" aria-label="Sıralama">
          {([["soon", "En yakın", Radio], ["strong", "En güçlü", Flame], ["all", "Tüm maçlar", List]] as const).map(([k, label, Icon]) => (
            <button key={k} type="button" role="tab" aria-selected={mode === k} onClick={() => setMode(k)}
              className={cx("inline-flex h-9 items-center gap-1.5 rounded-ctl px-3.5 text-[12.5px] font-medium", mode === k ? "bg-text text-bg" : "border border-line bg-surface text-text-2 hover:text-text")}>
              <Icon className="size-3.5" aria-hidden />{label}
            </button>
          ))}
        </div>
      </div>

      {q.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-72" />)}</div>
      ) : q.isError ? (
        <Card><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
      ) : mode === "all" ? (
        <AllMatchesTable items={items} skipped={d?.skipped ?? []} basic={!!basic} />
      ) : items.length === 0 ? (
        <Card><Empty title="Önümüzdeki 7 günde yayımlanmış tahmin yok">Takip edilen liglerde yaklaşan maçların tahminleri yazıldıkça burada görünür. Model yeterli veri olmayan maçlarda tahmin vermez.</Empty></Card>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((it) => <PickCard key={it.fixture_id} it={it} now={now} />)}
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-[12px] text-muted">
            <span>
              {d!.total} maçın tahmini hazır.{" "}
              {basic ? "Alt/üst ve karşılıklı gol seçimleri PRO ve ELITE paketlerde hesaba katılır. " : ""}
              Yüzdeler modelin olasılığıdır, bahis oranı değildir.
            </span>
            <span className="flex gap-3">
              <Link href="/kuponlar" className="inline-flex items-center gap-1 font-medium text-gold hover:underline">Hedef kazançlı kupon (ör. 50 ₺ → 1.000 ₺) <ArrowRight className="size-3.5" aria-hidden /></Link>
              <Link href="/maclar" className="inline-flex items-center gap-1 font-medium text-gold hover:underline">Tüm tahminler <ArrowRight className="size-3.5" aria-hidden /></Link>
            </span>
          </div>
        </>
      )}
    </section>
  );
}
