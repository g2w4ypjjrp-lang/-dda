"""A–Z araştırma protokolünün karar katmanı.

Bir tahmin kaydından (maçtan önce yazılmış, değiştirilemez) yedi karar üretir:
BANKO · DİREKT SKOR · KG VAR/YOK · İLK YARI · İKİNCİ YARI · TOPLAM GOL · OYNA/ELE.

İlkeler:
- Kararlar yalnızca **gerçekten elde olan** veriden çıkar. Kaynağın vermediği alanlar (oyuncu
  istatistikleri, xG, taktik veriler, ilk 11, haber, hava, oranlar) A–N kapsam listesinde
  "veri yok" olarak işaretlenir; uydurulmaz.
- Eşiği geçmeyen karar yerine açıkça "ELE" yazılır (nedeniyle).
- Çekirdek veri eksikse ya da veriler birbiriyle çelişiyorsa maç ELE'nir (protokol L ve N).
- Hesap arka plandadır; kullanıcıya olasılık gösterilmez. Eşikler aşağıda sabittir ve sonuç
  takibi (``evaluate``) aynı kodla, yalnızca maçtan önce yazılmış kayıt üzerinden yapılır.
"""

from __future__ import annotations

import math
from typing import Any

from mi_api.coupons.engine import Candidate, strongest_pick

VERSION = 2  # 2: BANKO / ADAY / ELE kararı, aday seçim, kısa gerekçe
ELE = "ELE"

# Eşikler (olasılık, arka planda).
BANKO_MIN_P = 0.85  # 0.75 ile maçların ~%98i "banko" oluyordu (1.5 Üst, 3.5 Alt): anlamsız
ADAY_MIN_P = 0.78  # banko eşiğinin altında ama izlenmeye değer seçim
KG_MIN_P = 0.60
TOTAL_MIN_P = 0.60
TOTAL_SAFE_P = 0.75
HALF_RESULT_MIN_P = 0.50
HALF_GOALS_MIN_P = 0.68
MIN_HISTORY = 10  # her iki takım için en az bu kadar geçmiş maç (A)
MAX_CONTRADICTIONS = 1  # daha fazlası → ELE (L)

BANKO_CODES = frozenset({"1x2", "double_chance", "total", "btts"})
RESULT_LABEL = {"1": "1", "X": "X", "2": "2"}


# --- Skor dağılımı yardımcıları ------------------------------------------------------------------


def _matrix(probs: dict[str, Any]) -> list[list[float]] | None:
    m = probs.get("score_matrix")
    if not isinstance(m, list) or not m:
        return None
    total = sum(map(sum, m))
    return [[v / total for v in row] for row in m] if total > 0 else None


def _binom(n: int, r: float) -> list[float]:
    return [math.comb(n, k) * r**k * (1 - r) ** (n - k) for k in range(n + 1)]


def _thin(m: list[list[float]], rh: float, ra: float) -> list[list[float]]:
    """Her golün bağımsız olarak bir yarıya düşmesi (binom inceltme): yarı skor dağılımı."""
    n = len(m)
    out = [[0.0] * n for _ in range(n)]
    for h in range(n):
        bh = _binom(h, rh)
        for a in range(len(m[h])):
            p = m[h][a]
            if p <= 0:
                continue
            ba = _binom(a, ra)
            for x, px in enumerate(bh):
                for y, py in enumerate(ba):
                    out[x][y] += p * px * py
    return out


def _result(m: list[list[float]]) -> dict[str, float]:
    home = sum(m[i][j] for i in range(len(m)) for j in range(len(m[i])) if i > j)
    draw = sum(m[i][i] for i in range(len(m)))
    return {"1": home, "X": draw, "2": max(0.0, 1.0 - home - draw)}


def _over(m: list[list[float]], line: float) -> float:
    return sum(m[i][j] for i in range(len(m)) for j in range(len(m[i])) if i + j > line)


def _half_call(m: list[list[float]], prefix: str) -> tuple[str, str | None]:
    """Yarı kararı: önce sonuç (1/X/2), olmazsa gol çizgisi; ikisi de eşiği geçmezse ELE."""
    res = _result(m)
    best = max(res, key=lambda k: res[k])
    if res[best] >= HALF_RESULT_MIN_P:
        return f"{prefix} {best}", None
    o05, o15 = _over(m, 0.5), _over(m, 1.5)
    if o05 >= HALF_GOALS_MIN_P:
        return f"{prefix} 0.5 ÜST", None
    if 1 - o15 >= HALF_GOALS_MIN_P:
        return f"{prefix} 1.5 ALT", None
    return ELE, "Bu yarı için hiçbir seçim karar eşiğini geçmiyor"


# --- Kapsam (A–N) ve çapraz kontrol --------------------------------------------------------------


def _num(features: dict[str, Any], key: str) -> float | None:
    v = features.get(key)
    return float(v) if isinstance(v, int | float) and not math.isnan(float(v)) else None


def coverage(
    features: dict[str, Any],
    data_quality: dict[str, Any],
    components: dict[str, Any] | None,
    referee: str | None,
    has_half: bool,
) -> list[dict[str, str]]:
    """Protokolün A–N bölümleri için gerçek veri durumu: var / kısmi / yok."""
    hh = int(data_quality.get("home_history") or 0)
    ah = int(data_quality.get("away_history") or 0)
    xg = float(data_quality.get("xg_coverage") or 0)
    rest = _num(features, "h_rest_days") is not None and _num(features, "a_rest_days") is not None
    models = sorted((components or {}).keys())

    def row(key: str, title: str, status: str, note: str) -> dict[str, str]:
        return {"key": key, "title": title, "status": status, "note": note}

    return [
        row("A", "Tarihsel takım verileri", "var" if min(hh, ah) >= MIN_HISTORY else "kısmi",
            f"Ev sahibi {hh}, deplasman {ah} geçmiş maç; son 3/5/10/20 maç formu, "
            "iç saha/deplasman ayrımı, rakip gücüne göre düzeltilmiş form."),
        row("B", "Oyuncu verileri", "yok",
            "Veri kaynağı oyuncu istatistiği, sakatlık ve ilk 11 vermiyor."),
        row("C", "Taktik ve oyun analizi", "yok",
            "Formasyon, pres, PPDA, geçiş ve duran top verisi kaynakta yok."),
        row("D", "Gol ve skor analizi", "var" if has_half else "kısmi",
            "Doğru skor dağılımı, KG, alt/üst" + (" ve ilk/ikinci yarı modeli." if has_half
            else "; ilk yarı modeli bu ligde testten geçmedi. Dakika bazlı gol verisi yok.")),
        row("E", "Teknik direktör", "yok", "Teknik direktör verisi kaynakta yok."),
        row("F", "Fiziksel ve psikolojik faktörler", "kısmi" if rest else "yok",
            "Dinlenme günü hesaplanıyor; seyahat, yorgunluk ve motivasyon verisi yok."),
        row("G", "Dış etkenler", "kısmi" if referee else "yok",
            (f"Hakem: {referee}. " if referee else "")
            + "Hava durumu, zemin, seyirci ve kart/penaltı eğilimi verisi yok."),
        row("H", "Lig ve organizasyon verileri", "var",
            "Lig fikstürü, puan durumu, ligin ev sahibi avantajı ve gol ortalaması (modelde)."),
        row("I", "Haber araştırması", "yok",
            "Kulüp açıklaması ve haber kaynağı bağlı değil; otomatik doğrulama yapılmıyor."),
        row("J", "İleri istatistikler", "kısmi" if xg > 0 else "yok",
            ("xG verisi kısmen var" if xg > 0 else "xG verisi yok")
            + "; xPTS, PPDA, progressive pass vb. kaynakta yok."),
        row("K", "Model ve simülasyon", "var",
            "Kullanılan modeller: " + (", ".join(models) if models else "—")
            + ". Test döneminde zayıf kalan model topluluğa alınmaz; Monte Carlo ile doğrulanır."),
        row("L", "Çapraz kontrol", "var", "Çelişkiler aşağıda listelenir."),
        row("M", "Maç öncesi son kontrol",
            "var" if data_quality.get("lineups_known") else "kısmi",
            "Maç verisi 30 dakikada bir yenilenir ve tahmin yeniden hesaplanır; "
            + ("ilk 11 biliniyor." if data_quality.get("lineups_known")
               else "resmî ilk 11, sakat/cezalı ve oran hareketi verisi yok.")),
        row("N", "Tamamlanma kuralı", "var",
            "Eksik alanlar işaretlendi; çekirdek veri (A, D, H, K) eksikse maç ELE'nir."),
    ]  # fmt: skip


def contradictions(
    features: dict[str, Any], one_x_two: dict[str, float], agreement: float | None
) -> list[str]:
    """Protokol L: birbirine zıt veri işaretleri (gerçek özelliklerden)."""
    out: list[str] = []
    d_ppg = _num(features, "d_ppg_5")
    fav_home = one_x_two.get("home", 0) > one_x_two.get("away", 0)
    if d_ppg is not None and d_ppg >= 0.8 and not fav_home:
        out.append("Ev sahibinin son 5 maç formu çok daha iyi ama model deplasmanı önde görüyor.")
    if d_ppg is not None and d_ppg <= -0.8 and fav_home:
        out.append("Deplasmanın son 5 maç formu çok daha iyi ama model ev sahibini önde görüyor.")
    for side, name in (("h", "Ev sahibi"), ("a", "Deplasman")):
        ppg, adj = _num(features, f"{side}_ppg_5"), _num(features, f"{side}_adj_form_10")
        if ppg is not None and adj is not None and ppg >= 2.0 and adj < -0.05:
            out.append(f"{name} son maçlarda puan topluyor ama rakip gücüne göre formu zayıf.")
        gf, ga = _num(features, f"{side}_gf_5"), _num(features, f"{side}_ga_5")
        if gf is not None and ga is not None and gf >= 2.0 and ga >= 1.6:
            out.append(f"{name} çok gol atıyor ama savunması da çok gol yiyor.")
        xgf, gf5 = _num(features, f"{side}_xgf_5"), _num(features, f"{side}_gf_5")
        if xgf is not None and gf5 is not None and gf5 - xgf >= 0.8:
            out.append(f"{name} xG'sinin belirgin üstünde gol atıyor (sürdürülemeyebilir).")
    # model_agreement = bileşen modellerin 1X2'de en büyük farkı (0,20 üstü zaten çekimser).
    if agreement is not None and agreement >= 0.12:
        out.append("Modeller arasında belirgin görüş ayrılığı var.")
    return out


# --- Kısa gerekçe ---------------------------------------------------------------------------------


def summary(
    features: dict[str, Any],
    one_x_two: dict[str, float],
    similar: dict[str, Any] | None,
    traits: dict[str, list[dict[str, Any]]] | None,
) -> list[str]:
    """Kısa gerekçe: form, güç farkı, benzer maçlar ve takım hafızası (yüzdesiz, sayılarla)."""
    out: list[str] = []
    hp, ap = _num(features, "h_ppg_5"), _num(features, "a_ppg_5")
    if hp is not None and ap is not None:
        out.append(f"Son 5 maç: ev sahibi maç başı {hp:.1f} puan, deplasman {ap:.1f} puan.")
    elo = _num(features, "elo_diff")
    if elo is not None and abs(elo) >= 40:
        side = "ev sahibi" if elo > 0 else "deplasman"
        out.append(f"Güç farkı {side} lehine (Elo farkı {abs(elo):.0f}).")
    elif elo is not None:
        out.append("Takımların güçleri birbirine yakın.")
    if similar and similar.get("n"):
        n = similar["n"]
        weak = " (zayıf kanıt)" if similar.get("strength") != "güçlü" else ""
        out.append(
            f"Benzer koşullardaki {n} geçmiş maç: {similar['home_won']} ev sahibi galibiyeti, "
            f"{similar['drawn']} beraberlik, {similar['away_won']} deplasman galibiyeti; "
            f"{similar['over25']} maçta 2.5 üst{weak}."
        )
    for side, label in (("home", "Ev sahibi"), ("away", "Deplasman")):
        for t in ((traits or {}).get(side) or [])[:2]:
            out.append(f"{label}: {t['text']}")
    return out


# --- Karar ---------------------------------------------------------------------------------------


def decide(
    *,
    status: str,
    probabilities: dict[str, Any] | None,
    reliability: str,
    features: dict[str, Any] | None,
    data_quality: dict[str, Any] | None,
    model_agreement: float | None,
    abstain_reasons: list[dict[str, Any]] | None,
    components: dict[str, Any] | None = None,
    referee: str | None = None,
    fixture_id: int = 0,
    similar: dict[str, Any] | None = None,
    traits: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    features = features or {}
    dq = data_quality or {}
    probs = probabilities or {}
    fh = probs.get("first_half") if isinstance(probs.get("first_half"), dict) else None
    has_half = bool(fh and fh.get("available") and fh.get("split"))
    cov = coverage(features, dq, components, referee, has_half)
    m = _matrix(probs) if status == "published" else None
    one_x_two = {k: float(v) for k, v in (probs.get("1x2") or {}).items()}
    conflicts = contradictions(features, one_x_two, model_agreement) if m else []

    reasons: list[str] = []
    if status != "published" or m is None:
        if status == "published":
            reasons.append("Tahmin kaydında skor dağılımı yok; karar üretilemez.")
        reasons += [str(r.get("message")) for r in (abstain_reasons or []) if r.get("message")]
        reasons = reasons or ["Model bu maç için tahmin yayımlamadı."]
        skipped = {"value": ELE, "reason": reasons[0]}
        return {
            "version": VERSION,
            "verdict": "ELE",
            "candidate": None,
            "summary": [],
            "play": False,
            "decisions": {
                k: dict(skipped)
                for k in ("banko", "score", "btts", "first_half", "second_half", "total")
            },
            "play_reasons": reasons,
            "coverage": cov,
            "contradictions": [],
        }

    hh, ah = int(dq.get("home_history") or 0), int(dq.get("away_history") or 0)
    if min(hh, ah) < MIN_HISTORY:
        reasons.append(f"Takımlardan birinin geçmiş maç sayısı az ({min(hh, ah)} < {MIN_HISTORY}).")
    if reliability == "low":
        reasons.append("Modelin bu ligdeki test güvenilirliği düşük.")
    if dq.get("stale"):
        reasons.append("Maç verisi güncel değil.")
    if len(conflicts) > MAX_CONTRADICTIONS:
        reasons.append("Veriler birbiriyle çelişiyor (çapraz kontrol).")

    def line(value: str, reason: str | None = None) -> dict[str, Any]:
        return {"value": value, "reason": reason}

    # 1) BANKO: en güçlü tek seçim; eşik + çekirdek veri + çelişki yok.
    #    ADAY: çekirdek veri sağlam, seçim banko eşiğinin biraz altında (izlenir, ayrıca sayılır).
    pick = strongest_pick(Candidate(0, fixture_id, probs, reliability, {}), BANKO_CODES)
    candidate: dict[str, Any] | None = None
    if pick is None or pick.probability < BANKO_MIN_P:
        banko = line(ELE, "Hiçbir seçim banko eşiğini geçmiyor.")
        if pick is not None and pick.probability >= ADAY_MIN_P and not reasons:
            candidate = {
                "value": pick.market.label,
                "market": pick.market.code,
                "pick": pick.market.pick,
            }
            banko["reason"] = f"Banko eşiğinin altında; aday seçim: {pick.market.label}."
    elif reasons:
        banko = line(ELE, reasons[0])
    else:
        banko = line(pick.market.label)
        banko["market"], banko["pick"] = pick.market.code, pick.market.pick

    # 2) DİREKT SKOR: ortak dağılımın en olası skoru.
    i, j = max(
        ((i, j) for i in range(len(m)) for j in range(len(m[i]))), key=lambda c: m[c[0]][c[1]]
    )
    score = line(f"{i}-{j}")
    score["home"], score["away"] = i, j

    # 3) KG
    kg_yes = sum(m[i][j] for i in range(1, len(m)) for j in range(1, len(m[i])))
    if kg_yes >= KG_MIN_P:
        btts = line("KG VAR")
    elif 1 - kg_yes >= KG_MIN_P:
        btts = line("KG YOK")
    else:
        btts = line(ELE, "KG için iki taraf da eşiğe yakın; net karar yok.")

    # 6) TOPLAM GOL
    o25 = _over(m, 2.5)
    if o25 >= TOTAL_MIN_P:
        total = line("2.5 ÜST")
    elif 1 - o25 >= TOTAL_MIN_P:
        total = line("2.5 ALT")
    elif _over(m, 1.5) >= TOTAL_SAFE_P:
        total = line("1.5 ÜST")
    elif 1 - _over(m, 3.5) >= TOTAL_SAFE_P:
        total = line("3.5 ALT")
    else:
        total = line(ELE, "Gol çizgilerinde net eğilim yok.")

    # 4–5) İLK YARI / İKİNCİ YARI: yalnızca ilk yarı modeli testten geçtiyse.
    if has_half:
        rh, ra = float(fh["split"]["home"]), float(fh["split"]["away"])  # type: ignore[index]
        v1, r1 = _half_call(_thin(m, rh, ra), "İY")
        v2, r2 = _half_call(_thin(m, 1 - rh, 1 - ra), "2Y")
        first_half, second_half = line(v1, r1), line(v2, r2)
    else:
        why = "İlk yarı modeli bu ligde testten geçmedi; yarı tahmini verilmiyor."
        first_half, second_half = line(ELE, why), line(ELE, why)

    play = banko["value"] != ELE
    if not play and not reasons:
        reasons.append(banko["reason"] or "Banko seçim yok.")
    verdict = "BANKO" if play else "ADAY" if candidate else "ELE"
    return {
        "version": VERSION,
        "verdict": verdict,
        "candidate": candidate,
        "summary": summary(features, one_x_two, similar, traits),
        "play": play,
        "decisions": {
            "banko": banko,
            "score": score,
            "btts": btts,
            "first_half": first_half,
            "second_half": second_half,
            "total": total,
        },
        "play_reasons": reasons if not play else [],
        "coverage": cov,
        "contradictions": conflicts,
    }


# --- Sonuç takibi --------------------------------------------------------------------------------


def _hit(value: str, h: int, a: int) -> bool | None:
    """Bir karar değerinin (ör. "2.5 ÜST", "İY X") verilen skorla tutup tutmadığı."""
    text = value.split(" ", 1)[1] if value.startswith(("İY ", "2Y ")) else value
    total = h + a
    if text in ("1", "X", "2"):
        return {"1": h > a, "X": h == a, "2": h < a}[text]
    if text.endswith(("ÜST", "ALT")):
        line_ = float(text.split()[0])
        return total > line_ if text.endswith("ÜST") else total < line_
    return None


def evaluate(
    decision: dict[str, Any], ft: tuple[int, int], ht: tuple[int, int] | None
) -> dict[str, bool | None]:
    """Sonuçlanmış maçta her kararın tutup tutmadığı (ELE → None)."""
    from mi_api.coupons.engine import market

    d = decision["decisions"]
    h, a = ft
    out: dict[str, bool | None] = {}
    b = d["banko"]
    out["banko"] = (
        None if b["value"] == ELE else bool(market(b["market"], b["pick"]).predicate(h, a, -1, -1))
    )
    c = decision.get("candidate")
    out["candidate"] = bool(market(c["market"], c["pick"]).predicate(h, a, -1, -1)) if c else None
    out["score"] = d["score"].get("home") == h and d["score"].get("away") == a
    kg = d["btts"]["value"]
    out["btts"] = None if kg == ELE else ((h > 0 and a > 0) == (kg == "KG VAR"))
    out["total"] = None if d["total"]["value"] == ELE else _hit(d["total"]["value"], h, a)
    if ht is None:
        out["first_half"] = out["second_half"] = None
    else:
        v1, v2 = d["first_half"]["value"], d["second_half"]["value"]
        out["first_half"] = None if v1 == ELE else _hit(v1, *ht)
        out["second_half"] = None if v2 == ELE else _hit(v2, h - ht[0], a - ht[1])
    return out
