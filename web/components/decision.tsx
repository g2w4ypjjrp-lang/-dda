"use client";

// A–Z araştırma protokolü: maç başına yedi karar (yüzdesiz) + araştırma kapsamı (A–N) + çapraz
// kontrol. Kararlar sunucuda, maçtan önce yazılmış tahmin kaydından üretilir; eşiği geçmeyen
// karar için "ELE" yazılır. Kaynakta olmayan veri "veri yok" olarak gösterilir, uydurulmaz.

import { AlertTriangle, CheckCircle2, CircleSlash, Lock, XCircle } from "lucide-react";
import Link from "next/link";

import type { Decision, DecisionKey, DecisionLocked, Prediction } from "@/lib/types";
import { Badge, Card, CardHeader, cx } from "./ui";

const ROWS: { key: DecisionKey; label: string }[] = [
  { key: "banko", label: "Banko" },
  { key: "result", label: "Maç sonucu" },
  { key: "score", label: "Direkt maç skoru" },
  { key: "first_half_score", label: "İlk yarı skoru" },
  { key: "first_half", label: "İlk yarı" },
  { key: "second_half", label: "İkinci yarı" },
  { key: "btts", label: "KG var / yok" },
  { key: "total", label: "Toplam gol" },
  { key: "best_bet", label: "En güçlü bahis" },
];
const RISK_TONE = { DÜŞÜK: "teal", ORTA: "amber", YÜKSEK: "red" } as const;
const STATUS_TONE = { var: "teal", kısmi: "amber", yok: "neutral" } as const;
const VERDICT_TONE = { BANKO: "bg-teal-soft text-teal", ADAY: "bg-amber-soft text-amber", ELE: "bg-surface-3 text-text-2" } as const;

export const isDecision = (d: Prediction["decision"]): d is Decision => !!d && !("locked" in d);

function ResultMark({ ok }: { ok: boolean | null | undefined }) {
  if (ok === undefined) return null;
  if (ok === null) return <span className="text-[11px] text-muted">sayılmadı</span>;
  return ok
    ? <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-teal"><CheckCircle2 className="size-4" aria-hidden />Tuttu</span>
    : <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-red"><XCircle className="size-4" aria-hidden />Tutmadı</span>;
}

export function DecisionLockedCard({ d }: { d: DecisionLocked }) {
  return (
    <Card>
      <div className="flex items-start gap-3 p-5 text-[13px] text-text-2">
        <Lock className="mt-0.5 size-4 shrink-0 text-gold" aria-hidden />
        <p>{d.label} {d.required_plan ?? "PRO"} paketinde açılır. <Link href="/paketler" className="font-medium text-gold hover:underline">Paketler</Link></p>
      </div>
    </Card>
  );
}

/** Yedi karar: BANKO · SKOR · KG · İY · 2Y · TOPLAM GOL · OYNA/ELE. Yüzde gösterilmez. */
export function DecisionCard({ d }: { d: Decision }) {
  return (
    <Card className="rise overflow-hidden">
      <CardHeader
        eyebrow="A–Z araştırma protokolü"
        title="Karar kartı"
        action={
          <span className="flex flex-wrap items-center justify-end gap-2">
            <Badge tone={RISK_TONE[d.risk]}>Risk: {d.risk}</Badge>
            <span className={cx("mi-neon-num rounded-ctl px-3 py-1 text-[13px] font-bold tracking-wide", VERDICT_TONE[d.verdict])}>
              KARAR: {d.verdict}
            </span>
          </span>
        }
      />
      {d.summary.length > 0 && (
        <div className="px-5 pt-3">
          <div className="mb-1 text-[11px] font-medium uppercase tracking-[0.12em] text-text-2">Kısa gerekçe</div>
          <ul className="list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-text-2">{d.summary.map((t) => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
      <dl className="mt-3 divide-y divide-line border-y border-line">
        {ROWS.map((r) => {
          const line = d.decisions[r.key];
          if (!line) return null;
          const ele = line.value === "ELE";
          return (
            <div key={r.key} className="grid grid-cols-[minmax(0,9.5rem)_1fr_auto] items-center gap-3 px-5 py-3">
              <dt className="text-[12px] font-medium uppercase tracking-[0.08em] text-text-2">{r.label}</dt>
              <dd className="min-w-0">
                <span className={cx("num text-[17px] font-bold", ele ? "text-muted" : r.key === "banko" ? "mi-neon-num text-gold" : "text-text")}>{line.value}</span>
                {ele && line.reason && <span className="mt-0.5 block text-[11.5px] text-muted">{line.reason}</span>}
                {r.key === "score" && d.score_alternatives.length > 1 && (
                  <span className="mt-0.5 block text-[11.5px] text-text-2">Alternatif skorlar: {d.score_alternatives.slice(1).map((a) => a.value).join(", ")}{d.results?.score_top3 !== undefined && d.results?.score_top3 !== null ? (d.results.score_top3 ? " · ilk 3 adayda tuttu" : " · ilk 3 adayda yok") : ""}</span>
                )}
              </dd>
              <dd><ResultMark ok={d.results?.[r.key]} /></dd>
            </div>
          );
        })}
        {d.candidate && (
          <div className="grid grid-cols-[minmax(0,9.5rem)_1fr_auto] items-center gap-3 px-5 py-3">
            <dt className="text-[12px] font-medium uppercase tracking-[0.08em] text-text-2">Aday seçim</dt>
            <dd className="num text-[16px] font-bold text-text">{d.candidate.value}</dd>
            <dd><ResultMark ok={d.results?.candidate} /></dd>
          </div>
        )}
      </dl>
      {!d.play && d.play_reasons.length > 0 && (
        <div className="flex items-start gap-2 px-5 py-3 text-[12.5px] text-text-2">
          <CircleSlash className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
          <span><strong className="text-text">{d.verdict === "ADAY" ? "Banko değil, aday:" : "Maç elendi:"}</strong> {d.play_reasons.join(" ")}</span>
        </div>
      )}
      {d.contradictions.length > 0 && (
        <div className="border-t border-line px-5 py-3">
          <div className="mb-1.5 flex items-center gap-2 text-[12px] font-semibold text-amber"><AlertTriangle className="size-4" aria-hidden />Çapraz kontrol: çelişkiler</div>
          <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-text-2">{d.contradictions.map((c) => <li key={c}>{c}</li>)}</ul>
        </div>
      )}
      <details className="group border-t border-line">
        <summary className="cursor-pointer list-none px-5 py-3 text-[12.5px] font-medium text-text-2 hover:text-text">
          Senaryo simülasyonları ve model çatışma denetimi
        </summary>
        <div className="space-y-4 border-t border-line px-5 py-4 text-[12.5px]">
          {d.scenarios.length ? (
            <ul className="space-y-1.5">{d.scenarios.map((sc) => <li key={sc.name}><strong className="text-text">{sc.name}:</strong> <span className="text-text-2">{sc.text}</span></li>)}</ul>
          ) : <p className="text-text-2">Senaryo simülasyonu için ilk yarı modeli bu ligde testten geçmedi.</p>}
          <p className="text-[11.5px] text-text-2">Simüle edilmeyenler: {d.unsimulated.join(" · ")}.</p>
          <div>
            <div className="mb-1 font-semibold text-text">Model çatışma düzeyi: {d.model_audit.level}</div>
            {d.model_audit.models.length > 0 && (
              <ul className="flex flex-wrap gap-2">{d.model_audit.models.map((m) => <li key={m.model} className="rounded-ctl border border-line px-2.5 py-1 text-text-2">{m.model}: <strong className="text-text">MS {m.pick}</strong></li>)}</ul>
            )}
            <p className="mt-1.5 text-text-2">{d.model_audit.note}</p>
          </div>
        </div>
      </details>
      <details className="group border-t border-line">
        <summary className="cursor-pointer list-none px-5 py-3 text-[12.5px] font-medium text-text-2 hover:text-text">
          Araştırma kapsamı (A–N): hangi veri var, hangisi yok
        </summary>
        <ul className="divide-y divide-line border-t border-line">
          {d.coverage.map((c) => (
            <li key={c.key} className="grid grid-cols-[2rem_1fr_auto] items-start gap-3 px-5 py-2.5 text-[12.5px]">
              <span className="font-mono font-semibold text-text-2">{c.key}</span>
              <span><span className="font-medium text-text">{c.title}</span><span className="block text-[11.5px] text-text-2">{c.note}</span></span>
              <Badge tone={STATUS_TONE[c.status]}>{c.status === "yok" ? "veri yok" : c.status}</Badge>
            </li>
          ))}
        </ul>
      </details>
      <p className="border-t border-line bg-bg-elevated px-5 py-2.5 text-[11.5px] text-muted">
        Kararlar maçtan önce yazılmış kayıttan üretilir ve değiştirilemez. Hiçbir maç kesin değildir; kazanç garantisi yoktur.
      </p>
    </Card>
  );
}
