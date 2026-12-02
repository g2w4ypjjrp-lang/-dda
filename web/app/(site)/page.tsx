"use client";

// Ana sayfa (sade): kısa başlık, veri durumu ve maç listesi — her maç için skor tahmini ve banko /
// tercih. Ayrıntılı analiz maç sayfasında; kupon ve başarı oranı kendi sayfalarında.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { BarChart3, ListChecks, Ticket } from "lucide-react";

import { DataStatusBanner } from "@/components/match";
import { MatchBoard } from "@/components/upcoming";
import { api } from "@/lib/api";
import { trToday } from "@/lib/format";
import type { FixtureList } from "@/lib/types";

const LINKS = [
  { href: "/kuponlar", icon: Ticket, title: "Kupon oluştur", body: "Banko ve tercihlerden kupon kur." },
  { href: "/maclar", icon: ListChecks, title: "Tüm maçlar ve sonuçlar", body: "Biten maçlar, canlı skorlar, ayrıntılı analiz." },
  { href: "/performans", icon: BarChart3, title: "Başarı oranı", body: "Tahminler gerçekte ne kadar tuttu?" },
];

export default function HomePage() {
  const day = trToday();
  const fixtures = useQuery({
    queryKey: ["fixtures", day],
    queryFn: () => api<FixtureList>(`/v1/football/fixtures?date=${day}`),
    refetchInterval: 60_000,
  });

  return (
    <div className="pb-10 pt-2">
      <header className="mb-4 sm:mb-5">
        <div className="mi-neon-line mb-3 rounded-full sm:mb-4" aria-hidden />
        <h1 className="text-[22px] font-bold leading-tight tracking-tight sm:text-[34px]">
          Maç tahminleri: <span className="text-gold">skor ve banko</span>
        </h1>
        <p className="mt-1.5 hidden max-w-2xl text-[14px] text-text-2 sm:block">
          Her maç için modelin skor tahmini. Güçlü favori varsa banko, yoksa en güçlü tercih yazılır. Maça dokunun, ayrıntılı analizi görün.
        </p>
      </header>

      <div className="mb-5"><DataStatusBanner status={fixtures.data} items={fixtures.data?.items} /></div>

      <MatchBoard />

      <nav aria-label="Diğer sayfalar" className="mt-10 grid gap-3 sm:grid-cols-3">
        {LINKS.map(({ href, icon: Icon, title, body }) => (
          <Link key={href} href={href} className="mi-card flex items-start gap-3 rounded-card border border-line bg-surface p-4 shadow-card hover:border-gold/50">
            <Icon className="mt-0.5 size-5 shrink-0 text-gold" aria-hidden />
            <span>
              <span className="block text-[14px] font-semibold text-text">{title}</span>
              <span className="block text-[12.5px] text-text-2">{body}</span>
            </span>
          </Link>
        ))}
      </nav>
    </div>
  );
}
