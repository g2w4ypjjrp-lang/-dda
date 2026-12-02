"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Dice5, Info, ListChecks, Save, ShieldAlert, Sparkles, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge, Button, Card, CardHeader, Empty, FormError, Notice, SessionError, Skeleton, cx } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { fmtDateTime, fmtTime, pct, sb, trToday } from "@/lib/format";
import { basket, useBasket } from "@/lib/basket";
import { useMe } from "@/lib/hooks";

interface DraftLeg {
  prediction_id: number; fixture_id: number; market: string; pick: string; label: string; probability: number;
  reliability: "high" | "medium" | "low"; home: string; away: string; kickoff_at: string; competition: { name: string };
}
interface Draft {
  profile: "low" | "balanced" | "high" | "manual" | "target"; legs: DraftLeg[]; joint_probability: number; one_in: number | null;
  monte_carlo: { runs: { n: number; p: number; std_error: number }[]; converged: boolean; note: string };
  assumption: string; risk: string; odds_note: string; disclaimer: string; params: Record<string, unknown>;
  candidates_considered?: number;
  target?: { requested_odds: number; fair_odds: number | null; note: string };
}
interface SavedLeg { position: number; home: string; away: string; kickoff_at: string; label: string; probability: number; result: string; score: { home: number; away: number } | null }
interface Saved { id: number; created_at: string; profile: string; status: string; joint_probability: number; legs: SavedLeg[] }

const PROFILES = [
  { key: "low", label: "Düşük risk", hint: "Seçim olasılığı ≥ %70" },
  { key: "balanced", label: "Dengeli", hint: "Seçim olasılığı %55–78" },
  { key: "high", label: "Yüksek risk", hint: "Seçim olasılığı %38–62" },
] as const;
const DAY_OPTIONS = [
  { days: 1, label: "Bugün" },
  { days: 3, label: "3 gün" },
  { days: 7, label: "7 gün" },
] as const;
const MARKETS = [
  { key: "1x2", label: "Maç sonucu" },
  { key: "double_chance", label: "Çifte şans" },
  { key: "total", label: "Alt/Üst" },
  { key: "btts", label: "Karşılıklı gol" },
  { key: "ht_1x2", label: "İlk yarı sonucu" },
  { key: "ht_total", label: "İY alt/üst" },
  { key: "ht_ft", label: "İY/MS" },
];
const REL = { high: { tone: "teal", label: "Yüksek" }, medium: { tone: "gold", label: "Orta" }, low: { tone: "neutral", label: "Düşük" } } as const;
const STATUS = { pending: { tone: "neutral", label: "Bekliyor" }, won: { tone: "teal", label: "Tuttu" }, lost: { tone: "red", label: "Tutmadı" }, void: { tone: "amber", label: "Geçersiz" } } as const;

function VirtualTicket({ couponId, probability }: { couponId: number; probability: number }) {
  const qc = useQueryClient();
  const [source, setSource] = useState<"model_fair" | "user_entered">("model_fair");
  const [odds, setOdds] = useState("");
  const place = useMutation({
    mutationFn: () => post<{ ticket: { stake_minor: number; odds: number } }>("/v1/virtual/tickets", {
      coupon_id: couponId, odds_source: source, ...(source === "user_entered" ? { odds } : {}),
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["virtual"] }),
  });
  if (place.data) {
    return (
      <Notice tone="teal">
        Sanal bilet açıldı: {sb(place.data.ticket.stake_minor)}, oran {place.data.ticket.odds.toFixed(2)}.{" "}
        <Link href="/sanal" className="font-medium text-gold hover:underline">Sanal Portföy</Link>
      </Notice>
    );
  }
  const noAccount = place.error instanceof ApiError && place.error.code === "no_account";
  return (
    <div className="space-y-3 rounded-ctl border border-line bg-bg-elevated p-4">
      <div className="text-[13px] font-medium">Sanal bilet aç <span className="text-muted">(gerçek para değildir)</span></div>
      <div className="flex flex-wrap gap-4 text-[12.5px]">
        <label className="flex items-center gap-2"><input type="radio" checked={source === "model_fair"} onChange={() => setSource("model_fair")} className="accent-[var(--mi-gold)]" />Model adil oranı ({(1 / probability).toFixed(2)})</label>
        <label className="flex items-center gap-2"><input type="radio" checked={source === "user_entered"} onChange={() => setSource("user_entered")} className="accent-[var(--mi-gold)]" />Kendi oranım</label>
        {source === "user_entered" && (
          <input aria-label="Oran" inputMode="decimal" placeholder="ör. 2.40" value={odds} onChange={(e) => setOdds(e.target.value.replace(",", "."))} className="num h-8 w-24 rounded-ctl border border-line-strong bg-bg px-2 text-sm" />
        )}
      </div>
      <p className="text-[11.5px] text-muted">
        {source === "model_fair" ? "Model adil oranı piyasa oranı değildir; model iyi kalibre ise beklenen sanal kâr sıfırdır." : "Girdiğiniz oran doğrulanmaz; EV bu orana göre hesaplanır."} Tutar, Sanal Portföy ayarlarınıza göre sunucuda hesaplanır.
      </p>
      {noAccount ? (
        <Notice tone="amber">Önce <Link href="/sanal" className="font-medium text-gold hover:underline">sanal portföy</Link> açın.</Notice>
      ) : <FormError error={place.error} />}
      <Button size="sm" variant="secondary" loading={place.isPending} disabled={source === "user_entered" && !odds} onClick={() => place.mutate()}>Sanal bilet aç</Button>
    </div>
  );
}

interface MarketEval {
  market: { source: string; complete: boolean; missing: number; total_odds: number | null; model_fair_odds: number | null; same_match_warning: boolean; note: string } | null;
  transfer: { automatic: boolean; reason: string; manual_steps: string[] };
  legs: (DraftLeg & { entered_odds?: number | null; model_fair_odds?: number | null; market_view?: string })[];
}

const parseOdds = (v: string | undefined) => {
  const n = Number((v ?? "").replace(",", "."));
  return Number.isFinite(n) && n >= 1.01 ? n : null;
};

/** Nesine'ye elle taşıma: oranları kullanıcı girer; sistem Nesine'ye bağlanmaz, bahis yapmaz. */
function NesinePanel({ d, odds, setOdds }: { d: Draft; odds: Record<number, string>; setOdds: (o: Record<number, string>) => void }) {
  const [copied, setCopied] = useState(false);
  const evalOdds = useMutation({
    mutationFn: () => post<MarketEval>("/v1/coupons/preview", { profile: d.profile === "target" ? "target" : "manual", legs: d.legs.map((l, i) => ({ prediction_id: l.prediction_id, market: l.market, pick: l.pick, odds: parseOdds(odds[i]) })) }),
  });
  const m = evalOdds.data?.market;
  const text = d.legs.map((l, i) => `${l.home} – ${l.away}: ${l.label}${parseOdds(odds[i]) ? ` (oran ${parseOdds(odds[i])})` : ""}`).join("\n");
  return (
    <div className="space-y-3 border-t border-line px-5 py-4" data-testid="nesine-panel">
      <div className="text-[13px] font-semibold">Nesine oranlarıyla değerlendir <span className="font-normal text-text-2">(isteğe bağlı, oranları Nesine'den siz girersiniz)</span></div>
      <div className="grid gap-2 sm:grid-cols-2">
        {d.legs.map((l, i) => (
          <label key={`${l.prediction_id}-${l.market}-${l.pick}`} className="flex items-center justify-between gap-3 rounded-ctl border border-line px-3 py-2 text-[12.5px]">
            <span className="min-w-0 truncate text-text-2">{l.home} – {l.away} · {l.label}</span>
            <input aria-label={`${l.home} – ${l.away} ${l.label} Nesine oranı`} inputMode="decimal" placeholder="oran" value={odds[i] ?? ""} onChange={(e) => setOdds({ ...odds, [i]: e.target.value })} className="num h-8 w-20 shrink-0 rounded-ctl border border-line-strong bg-bg px-2 text-sm text-text" />
          </label>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" loading={evalOdds.isPending} onClick={() => evalOdds.mutate()}>Oranlarla değerlendir</Button>
        <Button size="sm" variant="ghost" onClick={() => { void navigator.clipboard?.writeText(text).then(() => setCopied(true)); }}>{copied ? "Kopyalandı" : "Kupon listesini kopyala"}</Button>
      </div>
      <FormError error={evalOdds.error} />
      {m && (
        <div className="space-y-1.5 rounded-ctl border border-line bg-bg-elevated px-4 py-3 text-[12.5px]">
          <p><strong>Toplam oran (girdiğiniz):</strong> <span className="num">{m.total_odds ?? `eksik (${m.missing} seçim)`}</span> · <strong>Model adil oranı:</strong> <span className="num">{m.model_fair_odds}</span></p>
          <ul className="list-disc space-y-1 pl-5 text-text-2">{evalOdds.data!.legs.filter((l) => l.market_view).map((l) => <li key={`${l.prediction_id}-${l.pick}`}>{l.home} – {l.away} ({l.label}): {l.market_view}</li>)}</ul>
          {m.same_match_warning && <p className="text-amber">Aynı maçtan birden fazla seçim var; Nesine'de kombine edilemeyebilir.</p>}
          <p className="text-[11.5px] text-muted">{m.source}. {m.note}</p>
        </div>
      )}
      <div className="rounded-ctl border border-line px-4 py-3 text-[12px] text-text-2">
        <p className="font-semibold text-text">Nesine'ye aktarım: otomatik değil</p>
        <p className="mt-1">{evalOdds.data?.transfer.reason ?? "Nesine'nin herkese açık bir kupon aktarma veya hesap bağlama arayüzü yok; kupon otomatik aktarılmaz."}</p>
        <ol className="mt-1.5 list-decimal space-y-0.5 pl-5">
          {(evalOdds.data?.transfer.manual_steps ?? ["Nesine'de kendi hesabınızla oturum açın.", "Listedeki maçları ve bahis türlerini Nesine'de kendiniz seçin.", "Oynayıp oynamamaya siz karar verirsiniz; bu site bahis yapmaz."]).map((x) => <li key={x}>{x}</li>)}
        </ol>
      </div>
    </div>
  );
}

function DraftCard({ d, eyebrow, title, note, onSaved }: { d: Draft; eyebrow: string; title: string; note?: string; onSaved?: () => void }) {
  const qc = useQueryClient();
  const [saved, setSaved] = useState<number | null>(null);
  const [odds, setOdds] = useState<Record<number, string>>({});
  const save = useMutation({
    mutationFn: () => post<Saved>("/v1/coupons", { profile: d.profile, params: d.params ?? {}, legs: d.legs.map((l, i) => ({ prediction_id: l.prediction_id, market: l.market, pick: l.pick, odds: parseOdds(odds[i]) })) }),
    onSuccess: (c) => { setSaved(c.id); onSaved?.(); qc.invalidateQueries({ queryKey: ["coupons"] }); },
  });
  return (
    <Card className="rise">
      <CardHeader eyebrow={eyebrow} title={title} action={note ? <span className="text-[11.5px] text-muted">{note}</span> : undefined} />
      <ul className="mt-3 divide-y divide-line border-y border-line">
        {d.legs.map((l) => (
          <li key={`${l.prediction_id}-${l.market}-${l.pick}`} className="grid grid-cols-[1fr_auto] items-center gap-3 px-5 py-3">
            <div className="min-w-0">
              <Link href={`/maclar/${l.fixture_id}`} className="block truncate text-[13.5px] font-medium hover:text-gold">{l.home} – {l.away}</Link>
              <div className="text-[11.5px] text-muted">{l.competition.name} · {fmtTime(l.kickoff_at)}</div>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-[12.5px] text-text-2">{l.label}</span>
              <Badge tone={REL[l.reliability].tone}>{REL[l.reliability].label}</Badge>
              <span className="num w-12 text-right text-[14px] font-semibold">{pct(l.probability)}</span>
            </div>
          </li>
        ))}
      </ul>
      <div className="grid gap-5 p-5 sm:grid-cols-[auto_1fr]">
        <div className="rounded-ctl border border-line bg-bg-elevated px-5 py-4 text-center">
          <div className="eyebrow mb-1">Birleşik olasılık</div>
          <div className="num text-3xl font-semibold text-gold">{pct(d.joint_probability, 1)}</div>
          {d.one_in && <div className="mt-1 text-[11.5px] text-muted">≈ her {d.one_in.toFixed(1)} kupondan 1</div>}
        </div>
        <div className="space-y-2 text-[12.5px] leading-relaxed text-text-2">
          <p>{d.risk}</p>
          <p className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted">
            {d.monte_carlo.converged && <Badge tone="teal"><CheckCircle2 className="size-3" aria-hidden />Simülasyon doğruladı</Badge>}
            {d.monte_carlo.runs.map((r) => <span key={r.n} className="num">{r.n.toLocaleString("tr-TR")} sim: {pct(r.p, 1)} ± {pct(r.std_error, 2)}</span>)}
          </p>
          <p className="text-[11.5px] text-muted">{d.assumption}</p>
        </div>
      </div>
      <NesinePanel d={d} odds={odds} setOdds={setOdds} />
      <div className="flex flex-wrap items-center gap-3 border-t border-line px-5 py-4">
        <Button onClick={() => save.mutate()} loading={save.isPending} disabled={saved !== null}>
          <Save className="size-4" aria-hidden />{saved ? "Kaydedildi" : "Kuponu kaydet"}
        </Button>
        <span className="text-[11.5px] text-muted">Kayıtlı kupon değiştirilemez; sonuçlar maçlar bitince işlenir.</span>
        <FormError error={save.error} />
      </div>
      {saved && <div className="border-t border-line px-5 py-4"><VirtualTicket couponId={saved} probability={d.joint_probability} /></div>}
      <div className="space-y-1.5 border-t border-line bg-bg-elevated px-5 py-3 text-[11.5px] text-muted">
        <p className="flex items-start gap-2"><Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />{d.odds_note}</p>
        <p className="flex items-start gap-2"><Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />{d.disclaimer}</p>
      </div>
    </Card>
  );
}

/** Hedef kazanç özeti: sanal tutar × model adil oranı ve dürüst tutma olasılığı. */
function TargetSummary({ d, stake }: { d: Draft; stake: number }) {
  const fair = d.target?.fair_odds ?? 0;
  return (
    <Card className="rise overflow-hidden">
      <div className="grid gap-4 p-5 sm:grid-cols-3">
        <div>
          <div className="eyebrow mb-1">Sanal tutar</div>
          <div className="num text-2xl font-semibold">{stake.toLocaleString("tr-TR")} ₺</div>
        </div>
        <div>
          <div className="eyebrow mb-1">Model adil oranı</div>
          <div className="mi-neon-num num text-2xl font-bold text-gold">{fair.toLocaleString("tr-TR", { maximumFractionDigits: 2 })}</div>
        </div>
        <div>
          <div className="eyebrow mb-1">Olası sanal dönüş</div>
          <div className="mi-neon-num num text-2xl font-bold text-gold">{Math.round(stake * fair).toLocaleString("tr-TR")} ₺</div>
        </div>
      </div>
      <div className="space-y-1.5 border-t border-line bg-bg-elevated px-5 py-3 text-[12px] text-text-2">
        <p>Modele göre tutma olasılığı <strong className="num text-text">{pct(d.joint_probability, 1)}</strong>; yaklaşık her <strong className="num text-text">{d.one_in?.toFixed(0)}</strong> benzer kupondan 1'i tutar. Hiçbir maç kesin değildir.</p>
        <p className="text-muted">{d.target?.note}</p>
      </div>
    </Card>
  );
}

/** Maç sayfalarından "Kupona ekle" ile seçilenler. Olasılık sunucuda yeniden hesaplanır. */
function Basket() {
  const legs = useBasket();
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  const key = legs.map((l) => `${l.prediction_id}:${l.market}:${l.pick}`).join("|");
  const preview = useQuery({
    queryKey: ["coupon-preview", key],
    queryFn: () => post<Draft>("/v1/coupons/preview", { profile: "manual", legs: legs.map((l) => ({ prediction_id: l.prediction_id, market: l.market, pick: l.pick })) }),
    enabled: ready && legs.length > 0,
    retry: false,
  });
  if (!ready || legs.length === 0) return null;
  return (
    <div className="space-y-3" data-testid="basket">
      <Card>
        <CardHeader eyebrow="Seçimlerim" title={`Kupona eklenenler (${legs.length})`}
          action={<Button size="sm" variant="ghost" onClick={() => basket.clear()}><Trash2 className="size-3.5" aria-hidden />Temizle</Button>} />
        <ul className="mt-3 divide-y divide-line border-t border-line">
          {legs.map((l) => (
            <li key={`${l.prediction_id}-${l.market}-${l.pick}`} className="flex items-center gap-3 px-5 py-2.5 text-[12.5px]">
              <ListChecks className="size-4 shrink-0 text-muted" aria-hidden />
              <Link href={`/maclar/${l.fixture_id}`} className="min-w-0 flex-1 truncate hover:text-gold">{l.match}</Link>
              <span className="text-text-2">{l.label}</span>
              <button type="button" aria-label={`${l.label} kaldır`} onClick={() => basket.remove(l)} className="text-muted hover:text-text"><X className="size-4" aria-hidden /></button>
            </li>
          ))}
        </ul>
        {preview.isLoading && <Skeleton className="m-5 h-16" />}
        {preview.isError && (
          <div className="space-y-2 p-5">
            <FormError error={preview.error} />
            {preview.error instanceof ApiError && ["stale_prediction", "kickoff_passed", "abstained", "market_unavailable"].includes(preview.error.code) && (
              <p className="text-[12px] text-muted">Bu seçimi kaldırıp maç sayfasından yeniden ekleyin.</p>
            )}
          </div>
        )}
      </Card>
      {preview.data && (
        <DraftCard key={key} d={preview.data} eyebrow={`Kendi kuponum · ${preview.data.legs.length} seçim`} title="Seçimlerimin birleşik olasılığı" />
      )}
    </div>
  );
}

function History() {
  const q = useQuery({ queryKey: ["coupons"], queryFn: () => api<{ items: Saved[] }>("/v1/coupons") });
  return (
    <Card>
      <CardHeader eyebrow="Geçmiş" title="Kuponlarım" action={<span className="text-[11.5px] text-muted">Kayıtlar değiştirilemez</span>} />
      <div className="mt-3 divide-y divide-line border-t border-line">
        {q.isLoading ? <Skeleton className="m-5 h-24" /> : !q.data?.items.length ? (
          <Empty title="Henüz kayıtlı kupon yok">Oluşturduğunuz kuponu kaydettiğinizde maç sonuçlarıyla birlikte burada izlenir.</Empty>
        ) : q.data.items.map((c) => (
          <details key={c.id} className="group px-5 py-3.5">
            <summary className="flex cursor-pointer list-none items-center gap-3 text-[13px]">
              <Badge tone={STATUS[c.status as keyof typeof STATUS]?.tone ?? "neutral"}>{STATUS[c.status as keyof typeof STATUS]?.label ?? c.status}</Badge>
              <span className="font-medium">{c.legs.length} seçim</span>
              <span className="num text-text-2">Olasılık {pct(c.joint_probability, 1)}</span>
              <span className="ml-auto text-[11.5px] text-muted">{fmtDateTime(c.created_at)}</span>
            </summary>
            <ul className="mt-3 space-y-1.5">
              {c.legs.map((l) => (
                <li key={l.position} className="flex items-center gap-3 rounded-ctl bg-bg-elevated px-3 py-2 text-[12.5px]">
                  <span className="min-w-0 flex-1 truncate">{l.home} – {l.away}</span>
                  <span className="text-text-2">{l.label}</span>
                  <span className="num w-12 text-right">{pct(l.probability)}</span>
                  {l.score && <span className="num text-muted">{l.score.home}–{l.score.away}</span>}
                  <Badge tone={STATUS[l.result as keyof typeof STATUS]?.tone ?? "neutral"}>{STATUS[l.result as keyof typeof STATUS]?.label ?? l.result}</Badge>
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
    </Card>
  );
}

export default function CouponCenter() {
  const { data: me, isLoading, error: meError, refetch: meRetry } = useMe();
  const today = trToday();
  const [days, setDays] = useState(3);
  const [profile, setProfile] = useState<Draft["profile"]>("balanced");
  const [size, setSize] = useState(3);
  const [markets, setMarkets] = useState<string[]>([]);
  const [mode, setMode] = useState<"target" | "profile">("target");
  const [stake, setStake] = useState("50");
  const [goal, setGoal] = useState("1000");
  const stakeN = Number(stake.replace(",", ".")) || 0;
  const goalN = Number(goal.replace(",", ".")) || 0;
  const targetOdds = stakeN > 0 ? goalN / stakeN : 0;
  const targetOk = targetOdds >= 1.5 && targetOdds <= 1000;
  const generate = useMutation({
    mutationFn: (o?: { profile?: Draft["profile"]; size?: number; days?: number }) =>
      post<Draft>("/v1/coupons/generate", {
        date: today, days: o?.days ?? days, profile: o?.profile ?? profile, size: o?.size ?? size,
        ...(mode === "target" && !o?.profile ? { target_odds: Math.round(targetOdds * 100) / 100 } : {}),
        ...(markets.length ? { markets } : {}),
      }),
  });
  const d = generate.data;
  const err = generate.error instanceof ApiError ? generate.error : null;
  /** Yetersiz aday: tek tıkla daha geniş ayarla yeniden dene (ayarlar da güncellenir). */
  const retry = (o: { profile?: Draft["profile"]; size?: number; days?: number }) => {
    if (o.profile) { setProfile(o.profile); setMode("profile"); }
    if (o.size) setSize(o.size);
    if (o.days) setDays(o.days);
    generate.mutate(o);
  };

  return (
    <div className="py-8">
      <div className="eyebrow mb-2">Kupon Merkezi</div>
      <h1 className="text-[28px] font-semibold tracking-tight">Model tabanlı kupon oluşturucu</h1>
      <p className="mt-2 max-w-2xl text-[13.5px] leading-relaxed text-muted">
        Seçimler yalnızca yayımlanmış ve test edilmiş tahminlerden gelir. Birleşik olasılık; aynı maçtaki seçimler için
        ortak skor dağılımından, farklı maçlar için birlikte hesaplanır ve Monte Carlo simülasyonuyla doğrulanır.
        Sanal analizdir; gerçek bahis yapılmaz.
      </p>

      {isLoading ? <Skeleton className="mt-6 h-40" /> : meError && !me ? <div className="mt-6"><SessionError error={meError} onRetry={() => meRetry()} /></div> : !me ? (
        <Card className="mt-6"><Empty title="Kupon oluşturmak için giriş yapın" icon={<ShieldAlert className="size-5" aria-hidden />}>
          <Link href="/giris?next=/kuponlar" className="font-medium text-gold hover:underline">Giriş yapın</Link> veya <Link href="/kayit" className="font-medium text-gold hover:underline">ücretsiz hesap açın</Link>.
        </Empty></Card>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-[360px_1fr]">
          <Card className="h-fit">
            <CardHeader eyebrow="Ayarlar" title="Kupon nasıl kurulsun?" />
            <div className="mx-5 mt-4 grid grid-cols-2 gap-1 rounded-ctl border border-line bg-bg-elevated p-1" role="tablist" aria-label="Kupon türü">
              {([["target", "Hedef kazanç"], ["profile", "Risk profili"]] as const).map(([k, label]) => (
                <button key={k} type="button" role="tab" aria-selected={mode === k} onClick={() => setMode(k)}
                  className={cx("h-9 rounded-ctl text-[12.5px] font-semibold", mode === k ? "mi-btn-primary bg-gold text-accent-text" : "text-text-2 hover:text-text")}>
                  {label}
                </button>
              ))}
            </div>
            <form className="space-y-5 p-5" onSubmit={(e) => { e.preventDefault(); generate.mutate(); }}>
              {mode === "target" && (
                <fieldset className="space-y-3">
                  <legend className="mb-2 text-[13px] font-medium text-text-2">Sanal tutar ve hedef</legend>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-[12px] text-text-2">Sanal tutar (₺)
                      <input inputMode="decimal" value={stake} onChange={(e) => setStake(e.target.value)} className="num mt-1 h-10 w-full rounded-ctl border border-line-strong bg-bg-elevated px-3 text-sm text-text" />
                    </label>
                    <label className="block text-[12px] text-text-2">Hedef dönüş (₺)
                      <input inputMode="decimal" value={goal} onChange={(e) => setGoal(e.target.value)} className="num mt-1 h-10 w-full rounded-ctl border border-line-strong bg-bg-elevated px-3 text-sm text-text" />
                    </label>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {[5, 10, 20, 50].map((x) => (
                      <button key={x} type="button" onClick={() => setGoal(String(Math.round(stakeN * x)))} aria-pressed={Math.abs(targetOdds - x) < 0.01}
                        className={cx("h-8 rounded-full px-3 text-[12px] font-medium", Math.abs(targetOdds - x) < 0.01 ? "bg-gold-soft text-gold" : "border border-line text-text-2")}>
                        {x} kat
                      </button>
                    ))}
                  </div>
                  <p className={cx("text-[12px]", targetOk ? "text-text-2" : "text-red")}>
                    {targetOk
                      ? <>Hedef oran <strong className="num text-text">{targetOdds.toFixed(2)}</strong> · modele göre yaklaşık her <strong className="num text-text">{targetOdds.toFixed(0)}</strong> kupondan 1'i tutar.</>
                      : "Hedef dönüş, tutarın 1,5 ile 1000 katı arasında olmalı."}
                  </p>
                </fieldset>
              )}
              <fieldset>
                <legend className="mb-2 text-[13px] font-medium text-text-2">Hangi maçlar?</legend>
                <div className="flex gap-2">
                  {DAY_OPTIONS.map((o) => (
                    <button key={o.days} type="button" aria-pressed={days === o.days} onClick={() => setDays(o.days)} className={cx("h-9 flex-1 rounded-ctl text-[12.5px] font-medium", days === o.days ? "bg-text text-bg" : "border border-line text-text-2")}>
                      {o.label}
                    </button>
                  ))}
                </div>
              </fieldset>
              {mode === "profile" && (<>
              <fieldset>
                <legend className="mb-2 text-[13px] font-medium text-text-2">Risk profili</legend>
                <div className="space-y-2">
                  {PROFILES.map((p) => (
                    <label key={p.key} className={cx("flex cursor-pointer items-center justify-between rounded-ctl border px-3.5 py-2.5 text-[13px]", profile === p.key ? "tone-highlight border-gold/60 bg-gold-soft" : "border-line")}>
                      <span className="flex items-center gap-2.5">
                        <input type="radio" name="profile" value={p.key} checked={profile === p.key} onChange={() => setProfile(p.key)} className="accent-[var(--mi-gold)]" />
                        {p.label}
                      </span>
                      <span className="text-[11.5px] text-muted">{p.hint}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <label className="block">
                <span className="mb-2 block text-[13px] font-medium text-text-2">Maç sayısı</span>
                <select value={size} onChange={(e) => setSize(Number(e.target.value))} className="h-10 w-full rounded-ctl border border-line-strong bg-bg-elevated px-3 text-sm">
                  {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} maç</option>)}
                </select>
              </label>
              </>)}
              <details className="group">
                <summary className="cursor-pointer list-none text-[13px] font-medium text-text-2 hover:text-text">
                  Gelişmiş: piyasa seçimi <span className="text-muted">({markets.length ? `${markets.length} seçili` : "tümü"})</span>
                </summary>
                <div className="mt-2 flex flex-wrap gap-2">
                  {MARKETS.map((m) => (
                    <button key={m.key} type="button" aria-pressed={markets.includes(m.key)} onClick={() => setMarkets(markets.includes(m.key) ? markets.filter((x) => x !== m.key) : [...markets, m.key])}
                      className={cx("h-8 rounded-full px-3 text-[12px] font-medium", markets.includes(m.key) ? "bg-gold-soft text-gold" : "border border-line text-text-2")}>
                      {m.label}
                    </button>
                  ))}
                </div>
              </details>
              <Button type="submit" className="w-full" loading={generate.isPending} disabled={mode === "target" && !targetOk}><Sparkles className="size-4" aria-hidden />Kupon oluştur</Button>
            </form>
          </Card>

          <div className="space-y-6">
            <Basket />
            {generate.isError ? (
              <Card><div className="space-y-3 p-5">
                <FormError error={generate.error} />
                {err?.code === "insufficient_candidates" && (
                  <div className="flex flex-wrap gap-2">
                    {profile !== "high" && <Button size="sm" variant="secondary" onClick={() => retry({ profile: "high" })}>Yüksek risk ile dene</Button>}
                    {size > 1 && <Button size="sm" variant="secondary" onClick={() => retry({ size: Math.max(1, size - 1) })}>{size - 1} maçla dene</Button>}
                    {days < 7 && <Button size="sm" variant="secondary" onClick={() => retry({ days: 7 })}>7 günü tara</Button>}
                  </div>
                )}
                {(err?.code === "plan_required" || err?.code === "plan_limit") && (
                  <p className="text-[12.5px] text-muted">Kupon oluşturucu PRO ve ELITE paketlerde açıktır. <Link href="/paketler" className="font-medium text-gold hover:underline">Paketleri görün</Link>.</p>
                )}
              </div></Card>
            ) : !d ? (
              <Card><Empty title="Profil seçip kupon oluşturun" icon={<Dice5 className="size-5" aria-hidden />}>Model, seçtiğiniz olasılık bandına uyan ve güvenilirliği yeterli maçlardan en olası seçimleri önerir. Kendi seçimlerinizi maç sayfasındaki <strong className="text-text">+</strong> düğmeleriyle de ekleyebilirsiniz.</Empty></Card>
            ) : (
              <>
                {d.target && <TargetSummary d={d} stake={stakeN} />}
                <DraftCard key={generate.submittedAt} d={d} eyebrow={`${d.target ? "Hedef kazanç" : PROFILES.find((p) => p.key === d.profile)?.label} · ${d.legs.length} maç`} title="Önerilen kupon" note={`${d.candidates_considered} uygun maç tarandı`} />
              </>
            )}
            <History />
          </div>
        </div>
      )}
    </div>
  );
}
