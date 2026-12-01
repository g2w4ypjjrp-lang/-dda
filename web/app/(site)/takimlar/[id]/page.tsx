"use client";

// Takım davranış raporu: takım hafızasının en güncel anlık görüntüsü (gerçek sonuçlardan).
// Cümleler yalnızca yeterli örnekle ve lig ortalamasından belirgin farkla üretilir; sayılar
// gerçek maç sayımlarıdır. Kaynakta olmayan alanlar "veri yok" olarak listelenir.

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Brain } from "lucide-react";
import Link from "next/link";
import { use } from "react";

import { Card, CardHeader, Empty, ErrorState, Skeleton, TeamCrest } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import type { Block, TeamProfileView } from "@/lib/types";

function record(b: Block | undefined): string {
  if (!b || !b.n) return "veri yok";
  return `${b.n} maç: ${b.won} G, ${b.drawn} B, ${b.lost} M · maç başı ${b.ppg} puan`;
}

const SCENARIOS: { key: "ht_lead" | "ht_lead2" | "ht_level" | "ht_trail" | "ht_trail2"; label: string }[] = [
  { key: "ht_lead", label: "İlk yarıyı önde bitirince" },
  { key: "ht_lead2", label: "İlk yarıyı 2+ farkla önde bitirince" },
  { key: "ht_level", label: "İlk yarı berabere bitince" },
  { key: "ht_trail", label: "İlk yarıyı geride bitirince" },
  { key: "ht_trail2", label: "İlk yarıyı 2+ farkla geride bitirince" },
];

export default function TeamPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const q = useQuery({ queryKey: ["team-profile", id], queryFn: () => api<TeamProfileView>(`/v1/football/teams/${id}/profile`) });
  const d = q.data;
  const p = d?.profile;
  return (
    <div className="py-8">
      <Link href="/maclar" className="inline-flex items-center gap-1.5 text-[13px] text-text-2 hover:text-text"><ArrowLeft className="size-4" aria-hidden /> Tüm tahminler</Link>
      {q.isLoading ? <Skeleton className="mt-6 h-72" /> : q.isError || !d ? (
        <Card className="mt-6"><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
      ) : (
        <>
          <div className="mt-4 flex items-center gap-4">
            <TeamCrest name={d.team.name} logo={d.team.logo_url} size={48} />
            <div>
              <div className="eyebrow mb-1">Takım davranış raporu</div>
              <h1 className="text-[28px] font-semibold tracking-tight">{d.team.name}</h1>
              {d.computed_at && <p className="text-[12px] text-text-2">Hafıza güncellendi: {fmtDateTime(d.computed_at)} · {d.snapshots} sürüm</p>}
            </div>
          </div>
          {!p ? (
            <Card className="mt-6"><Empty title="Bu takım için hafıza henüz oluşmadı" icon={<Brain className="size-5" aria-hidden />}>Takımın sonuçlanmış maçları işlendikçe davranış raporu burada oluşur.</Empty></Card>
          ) : (
            <div className="mt-6 grid gap-6 lg:grid-cols-2">
              <Card className="lg:col-span-2">
                <CardHeader eyebrow={`Son ${p.matches} maçtan öğrenilen`} title="Öne çıkan davranışlar" />
                {p.traits.length ? (
                  <ul className="space-y-2 p-5 text-[14px] leading-relaxed text-text">
                    {p.traits.map((t) => <li key={t.key} className="flex gap-2"><span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-gold" />{t.text}</li>)}
                  </ul>
                ) : (
                  <p className="p-5 text-[13px] text-text-2">Lig ortalamasından belirgin biçimde ayrışan bir davranış bulunmadı ya da örnek henüz yetersiz.</p>
                )}
              </Card>
              <Card>
                <CardHeader eyebrow="Skor durumu" title="İlk yarı sonucuna göre maç sonu" />
                <dl className="divide-y divide-line border-t border-line text-[13px]">
                  {SCENARIOS.map((s) => (
                    <div key={s.key} className="grid grid-cols-[1fr_auto] gap-3 px-5 py-2.5"><dt className="text-text-2">{s.label}</dt><dd className="num text-right text-text">{record(p.scenarios[s.key])}</dd></div>
                  ))}
                  <div className="grid grid-cols-[1fr_auto] gap-3 px-5 py-2.5"><dt className="text-text-2">İlk yarıda gol yiyince 2. yarıda gol attı</dt><dd className="num text-text">{p.scenarios.conceded_h1.n ? `${p.scenarios.conceded_h1.n} maçın ${p.scenarios.conceded_h1.scored_h2}'inde` : "veri yok"}</dd></div>
                  <div className="grid grid-cols-[1fr_auto] gap-3 px-5 py-2.5"><dt className="text-text-2">İlk yarıda gol atamayınca maçta gol attı</dt><dd className="num text-text">{p.scenarios.blank_h1.n ? `${p.scenarios.blank_h1.n} maçın ${p.scenarios.blank_h1.scored_h2}'inde` : "veri yok"}</dd></div>
                </dl>
              </Card>
              <Card>
                <CardHeader eyebrow="Koşullar" title="İç saha, rakip gücü, dinlenme" />
                <dl className="divide-y divide-line border-t border-line text-[13px]">
                  {[
                    ["İç saha", p.home], ["Deplasman", p.away],
                    ["Güçlü rakiplere karşı", p.strength.strong], ["Denk rakiplere karşı", p.strength.similar], ["Zayıf rakiplere karşı", p.strength.weak],
                    ["3 gün ya da az dinlenince", p.rest.short], ["4–6 gün dinlenince", p.rest.normal], ["7+ gün dinlenince", p.rest.long],
                  ].map(([label, b]) => (
                    <div key={label as string} className="grid grid-cols-[1fr_auto] gap-3 px-5 py-2.5"><dt className="text-text-2">{label as string}</dt><dd className="num text-right text-text">{record(b as Block)}</dd></div>
                  ))}
                </dl>
              </Card>
              <Card>
                <CardHeader eyebrow="Yarılar" title="İlk yarı / ikinci yarı gol ortalaması" />
                {p.halves.n ? (
                  <dl className="grid grid-cols-2 gap-4 p-5 text-[13px]">
                    <div><dt className="text-text-2">İlk yarı attığı / yediği</dt><dd className="num text-[18px] font-semibold">{p.halves.h1_gf} / {p.halves.h1_ga}</dd></div>
                    <div><dt className="text-text-2">İkinci yarı attığı / yediği</dt><dd className="num text-[18px] font-semibold">{p.halves.h2_gf} / {p.halves.h2_ga}</dd></div>
                    <p className="col-span-2 text-[11.5px] text-text-2">{p.halves.n} maç (ilk yarı skoru bilinen maçlar).</p>
                  </dl>
                ) : <p className="p-5 text-[13px] text-text-2">İlk yarı skoru verisi yok.</p>}
              </Card>
              <Card>
                <CardHeader eyebrow="Gol alışkanlıkları" title={`Son ${p.goals.n} maç`} />
                <dl className="grid grid-cols-2 gap-3 p-5 text-[13px]">
                  <div><dt className="text-text-2">KG var</dt><dd className="num font-semibold">{p.goals.btts} maç</dd></div>
                  <div><dt className="text-text-2">2.5 üst</dt><dd className="num font-semibold">{p.goals.over25} maç</dd></div>
                  <div><dt className="text-text-2">Gol yemedi</dt><dd className="num font-semibold">{p.goals.clean_sheets} maç</dd></div>
                  <div><dt className="text-text-2">Gol atamadı</dt><dd className="num font-semibold">{p.goals.failed_to_score} maç</dd></div>
                </dl>
              </Card>
              <Card className="lg:col-span-2">
                <CardHeader eyebrow="Kapsam" title="Bu raporda olmayanlar (veri yok)" />
                <ul className="list-disc space-y-1 p-5 pl-10 text-[12.5px] text-text-2">{p.unavailable.map((u) => <li key={u}>{u}</li>)}</ul>
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  );
}
