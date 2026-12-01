"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ReferenceLine } from "recharts";

import { Card, CardHeader, Empty, ErrorState, Skeleton, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { num, pct } from "@/lib/format";
import type { LearningReport, Performance, ResultKey, ReviewPicks } from "@/lib/types";

const METHOD = [
  { t: "Zaman sıralı test", d: "Model, ayar seçiminde hiç kullanılmamış sonraki dönemde ölçülür; geçmişe bakarak kendini kandıramaz." },
  { t: "Brier skoru", d: "Olasılıkların gerçekleşen sonuçtan ne kadar uzak olduğunu ölçer. 0 kusursuz; tekdüze tahmin ≈ 0.667." },
  { t: "Log loss", d: "Yanlış ve aşırı emin tahminleri sert cezalandırır. Tekdüze tahmin = 1.099; daha düşük daha iyi." },
  { t: "Kalibrasyon", d: "\"%60\" dediğimiz maçların yaklaşık %60'ı gerçekleşmeli. Grafikteki noktalar köşegene ne kadar yakınsa o kadar iyi." },
];

const DECISION_LABELS: Record<ResultKey, string> = {
  banko: "Banko", candidate: "Aday", result: "Maç sonucu (1X2)", score: "Doğru skor (Top-1)", score_top3: "Skor ilk 3 aday",
  first_half_score: "İlk yarı skoru", btts: "KG var / yok", first_half: "İlk yarı", second_half: "İkinci yarı", total: "Toplam gol", best_bet: "En güçlü bahis",
};
const PERIODS = [{ key: "day", label: "Günlük" }, { key: "week", label: "Haftalık" }, { key: "month", label: "Aylık" }] as const;

function hits(made: number, hit: number) {
  return made ? `${hit}/${made}` : "—";
}

/** Öğrenme raporu: lig, senaryo, takım ve hata kategorisi bazında (yalnızca gerçek sonuçlar). */
function LearningReportSection() {
  const [period, setPeriod] = useState<"day" | "week" | "month">("week");
  const q = useQuery({ queryKey: ["report", period], queryFn: () => api<LearningReport>(`/v1/predictions/report?period=${period}`) });
  const r = q.data;
  const table = (rows: ReviewPicks[], empty: string) =>
    rows.length ? (
      <table className="mi-table w-full text-[12.5px]">
        <thead><tr className="text-left text-text-2"><th className="px-4 py-2 font-medium">Ad</th><th className="px-2 py-2 font-medium">Maç</th><th className="px-2 py-2 font-medium">Banko</th><th className="px-2 py-2 font-medium">Aday</th><th className="px-2 py-2 font-medium">Toplam gol</th><th className="px-2 py-2 font-medium">Skor</th></tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.name} className="border-t border-line"><td className="px-4 py-2">{x.name}</td><td className="num px-2">{x.matches}</td><td className="num px-2">{hits(x.banko_made, x.banko_hit)}</td><td className="num px-2">{hits(x.candidate_made, x.candidate_hit)}</td><td className="num px-2">{hits(x.total_made, x.total_hit)}</td><td className="num px-2">{x.score_hit}</td></tr>
        ))}</tbody>
      </table>
    ) : <p className="px-5 py-4 text-[12.5px] text-text-2">{empty}</p>;
  return (
    <Card className="mt-6">
      <CardHeader eyebrow="Öğrenme raporu" title="Tahmin ve hata analizi"
        action={
          <div className="flex gap-1" role="tablist" aria-label="Dönem">
            {PERIODS.map((p) => (
              <button key={p.key} type="button" role="tab" aria-selected={period === p.key} onClick={() => setPeriod(p.key)}
                className={period === p.key ? "h-8 rounded-ctl bg-text px-3 text-[12px] font-medium text-bg" : "h-8 rounded-ctl border border-line px-3 text-[12px] font-medium text-text-2"}>{p.label}</button>
            ))}
          </div>
        } />
      {q.isLoading ? <Skeleton className="m-5 h-40" /> : !r ? null : r.matches === 0 ? (
        <Empty title="Bu dönemde sonuçlanmış maç yok">Maçlar bittikçe her tahmin incelenir; kararlar, hatalar ve nedenleri burada raporlanır.</Empty>
      ) : (
        <div className="space-y-5 p-5">
          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-ctl border border-line bg-bg-elevated px-4 py-3"><div className="text-[11px] uppercase tracking-[0.1em] text-text-2">İncelenen maç</div><div className="num text-[22px] font-bold">{r.matches}</div></div>
            {(["BANKO", "ADAY", "ELE"] as const).map((v) => (
              <div key={v} className="rounded-ctl border border-line bg-bg-elevated px-4 py-3"><div className="text-[11px] uppercase tracking-[0.1em] text-text-2">Karar: {v}</div><div className="num text-[22px] font-bold">{r.verdicts[v]}</div></div>
            ))}
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <div className="rounded-ctl border border-line"><div className="border-b border-line px-4 py-2 text-[12.5px] font-semibold">Lig bazında</div>{table(r.leagues, "Veri yok.")}</div>
            <div className="rounded-ctl border border-line"><div className="border-b border-line px-4 py-2 text-[12.5px] font-semibold">Senaryo bazında (ilk yarı durumu)</div>{table(r.scenarios, "Veri yok.")}</div>
            <div className="rounded-ctl border border-line"><div className="border-b border-line px-4 py-2 text-[12.5px] font-semibold">En isabetli takımlar</div>{table(r.teams_best, "En az 3 değerlendirilmiş maçı olan takım yok.")}</div>
            <div className="rounded-ctl border border-line"><div className="border-b border-line px-4 py-2 text-[12.5px] font-semibold">Hata kategorileri</div>
              {r.errors.length ? (
                <ul className="divide-y divide-line text-[12.5px]">{r.errors.map((e) => <li key={e.category} className="flex justify-between px-4 py-2"><span>{e.category}</span><span className="num font-semibold">{e.count}</span></li>)}</ul>
              ) : <p className="px-4 py-3 text-[12.5px] text-text-2">Hata kaydı yok.</p>}
            </div>
          </div>
          <p className="text-[11.5px] text-text-2">ROI ve CLV: {r.odds_note}</p>
        </div>
      )}
    </Card>
  );
}

/** Karar kartının karnesi: kaç karar verildi, kaçı tuttu (ELE denenler sayılmaz). */
function DecisionRecord({ d }: { d: NonNullable<Performance["decisions"]> }) {
  return (
    <Card className="mt-6">
      <CardHeader eyebrow="A–Z protokolü" title="Karar kartının karnesi" action={<span className="text-[11.5px] text-muted">{d.settled} sonuçlanmış maç · {d.played} maçta OYNA</span>} />
      {d.settled === 0 ? (
        <Empty title="Henüz sonuçlanmış karar yok">Maçlar bittikçe her kararın tutup tutmadığı burada sayılır. Örnek veya tahmini rakam gösterilmez.</Empty>
      ) : (
        <div className="grid gap-4 p-5 sm:grid-cols-3 lg:grid-cols-6">
          {(Object.keys(DECISION_LABELS) as ResultKey[]).map((k) => {
            const s = d.stats[k] ?? { made: 0, hit: 0 };
            return (
              <div key={k} className="rounded-ctl border border-line bg-bg-elevated px-4 py-3">
                <div className="text-[11px] font-medium uppercase tracking-[0.1em] text-text-2">{DECISION_LABELS[k]}</div>
                <div className="num mt-1 text-[22px] font-bold text-text">{s.made ? `${s.hit}/${s.made}` : "—"}</div>
                <div className="text-[11.5px] text-text-2">{s.made ? "tuttu / verilen karar" : "karar verilmedi"}</div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/** Gerçek başarı testi: eğitimde hiç görülmemiş test döneminde (walk-forward) ölçülen isabet. */
function ModelTests({ rows }: { rows: NonNullable<Performance["model_tests"]> }) {
  if (!rows.length) return null;
  const f = (hit: number | null, n: number | null) => (hit != null && n ? `${hit}/${n}` : "veri yok");
  return (
    <Card className="mt-6">
      <CardHeader eyebrow="Gerçek başarı testi" title="Görülmemiş test döneminde isabet (lig bazında)" />
      <div className="overflow-x-auto">
        <table className="mi-table w-full min-w-[640px] text-[12.5px]">
          <thead><tr className="text-left text-text-2"><th className="px-4 py-2 font-medium">Lig</th><th className="px-2 py-2 font-medium">Test maçı</th><th className="px-2 py-2 font-medium">Doğru skor (Top-1)</th><th className="px-2 py-2 font-medium">Skor ilk 3</th><th className="px-2 py-2 font-medium">KG</th><th className="px-2 py-2 font-medium">2.5 alt/üst</th><th className="px-2 py-2 font-medium">Log loss</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.scope} className="border-t border-line"><td className="px-4 py-2">{r.scope}</td><td className="num px-2">{r.score_n ?? r.n ?? "—"}</td><td className="num px-2">{f(r.top1_hits, r.score_n)}</td><td className="num px-2">{f(r.top3_hits, r.score_n)}</td><td className="num px-2">{f(r.btts_hits, r.score_n)}</td><td className="num px-2">{f(r.over_under_25_hits, r.score_n)}</td><td className="num px-2">{num(r.log_loss, 3)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <p className="px-5 py-3 text-[11.5px] text-text-2">Her ligin son döneminin maçları eğitimde kullanılmadan, yalnızca maçtan önce bilinenlerle tahmin edilip gerçek sonuçla karşılaştırılır. "veri yok": model bu ölçümden önce eğitildi; haftalık yeniden eğitimde dolar. ROI ve CLV için oran verisi gerekir (M-G2).</p>
    </Card>
  );
}

export default function PerformancePage() {
  const q = useQuery({ queryKey: ["performance"], queryFn: () => api<Performance>("/v1/predictions/performance") });
  const d = q.data;
  return (
    <div className="py-8">
      <div className="eyebrow mb-2">Başarı Oranı</div>
      <h1 className="text-[28px] font-semibold tracking-tight">Gerçekleşmiş tahmin performansı</h1>
      <p className="mt-2 max-w-2xl text-[13.5px] leading-relaxed text-muted">
        Bu sayfadaki her rakam, maç başlamadan önce kaydedilmiş ve sonradan değiştirilemeyen tahminlerden hesaplanır.
        Çekimser kalınan maçlar ayrıca sayılır.
      </p>

      {d?.decisions && <DecisionRecord d={d.decisions} />}
      {d?.model_tests && <ModelTests rows={d.model_tests} />}
      <LearningReportSection />

      {q.isLoading ? (
        <Skeleton className="mt-6 h-72" />
      ) : q.isError || !d ? (
        <Card className="mt-6"><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
      ) : d.data_status !== "ok" ? (
        <Card className="mt-6">
          <Empty title="Henüz sonuçlanmış tahmin yok">
            İlk gerçek tahminler sonuçlandıkça Brier skoru, log loss ve kalibrasyon grafiği burada yayımlanacak.
            {d.settled_abstained ? ` Şu ana kadar ${d.settled_abstained} maçta çekimser kalındı.` : ""}
          </Empty>
        </Card>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_1.4fr]">
          <Card className="p-6">
            <div className="grid grid-cols-2 gap-6">
              <Stat label="Sonuçlanan tahmin" value={d.settled_published} hint={`son ${d.window_days} gün`} />
              <Stat label="Çekimser" value={d.settled_abstained} />
              <Stat label="Brier" value={num(d.brier, 3)} hint="tekdüze ≈ 0.667" />
              <Stat label="Log loss" value={num(d.log_loss, 3)} hint={`tekdüze ${num(d.uniform_log_loss, 3)}`} />
              <Stat label="İsabet" value={pct(d.accuracy)} hint="tek başına başarı ölçüsü değildir" />
              <Stat
                label="İlk yarı log loss"
                value={d.first_half ? num(d.first_half.log_loss, 3) : "Veri yok"}
                hint={d.first_half ? `${d.first_half.settled} sonuçlanan İY tahmini` : "Yayımlanmış ve sonuçlanmış İY tahmini yok"}
              />
            </div>
          </Card>
          <Card>
            <CardHeader eyebrow="Güvenilirlik diyagramı" title="Tahmin edilen ↔ gerçekleşen" />
            <div className="h-72 p-4">
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 10, right: 16, bottom: 24, left: 0 }}>
                  <CartesianGrid stroke="var(--mi-line)" />
                  <XAxis type="number" dataKey="mean_confidence" domain={[0, 1]} tickFormatter={(v) => `%${Math.round(v * 100)}`} stroke="var(--mi-muted)" fontSize={11} name="Tahmin" />
                  <YAxis type="number" dataKey="observed_rate" domain={[0, 1]} tickFormatter={(v) => `%${Math.round(v * 100)}`} stroke="var(--mi-muted)" fontSize={11} name="Gerçekleşen" />
                  <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--mi-line-strong)" strokeDasharray="4 4" />
                  <Tooltip
                    cursor={{ stroke: "var(--mi-line-strong)" }}
                    contentStyle={{ background: "var(--mi-surface-2)", border: "1px solid var(--mi-line-strong)", borderRadius: 8, fontSize: 12 }}
                    formatter={(v) => `%${(Number(v) * 100).toFixed(1)}`}
                  />
                  <Scatter data={d.reliability} fill="var(--mi-gold)" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </div>
      )}

      <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {METHOD.map((m) => (
          <Card key={m.t} className="p-5">
            <h2 className="text-[14px] font-semibold">{m.t}</h2>
            <p className="mt-2 text-[12.5px] leading-relaxed text-muted">{m.d}</p>
          </Card>
        ))}
      </div>
    </div>
  );
}
