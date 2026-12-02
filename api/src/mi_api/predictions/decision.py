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

VERSION = 5  # 5: skor kartın MS / 2.5 / KG kararlarıyla uyumlu (MS 1 + 1-1 çelişkisi giderildi);
#            2: BANKO/ADAY/ELE + gerekçe; 3: MS, skor adayları, İY skoru, en güçlü bahis,
#            risk, senaryo simülasyonları, model çatışma denetimi; 4: banko ve en güçlü bahis
#            yalnızca MS / 2.5 Alt-Üst / KG (1.5 Üst, 3.5 Alt, çifte şans yok), tek skor (alternatif
#            yok), eşikler 7 ligin görülmemiş maçlarında ölçüldü (docs/18-denetim-raporu.md)
ELE = "ELE"

# Eşikler (olasılık, arka planda).
# Sürüm 4 eşikleri 7 ligin (Premier League, Championship, Bundesliga, Serie A, La Liga, Ligue 1,
# Süper Lig) modelin hiç görmediği 1.151 maçında ölçüldü (docs/18-denetim-raporu.md):
# - Maç sonucu olasılıkları gerçekle uyumlu (ör. %65–75 denen maçların ~%76'sı tuttu).
# - 2.5 Alt/Üst ve KG'de model aşırı emin (%65–75 denen seçimlerin ~%55–58'i tuttu). Bu yüzden
#   BANKO yalnızca maç sonucundan çıkar.
# - MS ≥ 0,65: seçim döneminde %78,9, ayrı doğrulama döneminde %70,4 tuttu (maçların ~%14'ü,
#   ortalama kapanış oranı ~1.42). Eşiği yükseltmek doğrulamada isabeti artırmadı.
BANKO_MIN_P = 0.65  # maç sonucu (1/X/2) seçiminin olasılığı
ADAY_MIN_P = 0.60  # banko eşiğinin biraz altı (doğrulamada ~%69), izlenir ve ayrıca sayılır
KG_MIN_P = 0.60
RESULT_MIN_P = 0.45  # maç sonucu (1/X/2) kararı için en olası sonucun alt sınırı
BEST_BET_MIN_P = 0.55  # en güçlü bahis: MS (doğrulamada ~%66)
GOALS_BEST_MIN_P = 0.70  # MS zayıfsa 2.5 / KG ancak bu güçte en güçlü bahis olur
LETTER = {"home": "1", "draw": "X", "away": "2"}
TOTAL_MIN_P = 0.60
HALF_RESULT_MIN_P = 0.50
MIN_HISTORY = 10  # her iki takım için en az bu kadar geçmiş maç (A)
MAX_CONTRADICTIONS = 1  # daha fazlası → ELE (L)

BANKO_CODES = frozenset({"1x2"})  # banko yalnızca maç sonucu
GOAL_CODES = frozenset({"total", "btts"})  # 2.5 Alt/Üst, KG (coupons.engine.STRONG_PICKS)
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
    """Yarı kararı: yalnızca yarı sonucu (1/X/2); eşiği geçmezse ELE.

    Sürüm 4: "0.5 Üst", "1.5 Alt" gibi kendiliğinden tutan gol çizgileri verilmez (kullanıcı kararı;
    v3'te yarı kararlarının ~%70'i bunlardı)."""
    res = _result(m)
    best = max(res, key=lambda k: res[k])
    if res[best] >= HALF_RESULT_MIN_P:
        return f"{prefix} {best}", None
    return ELE, "Bu yarının sonucunda belirgin bir taraf yok"


ScorePred = Any  # Callable[[int, int], bool] | None


def _result_pred(value: str) -> ScorePred:
    """ "MS 1" / "MS X" / "MS 2" → skor koşulu; ELE → koşul yok."""
    return {
        "MS 1": lambda h, a: h > a,
        "MS X": lambda h, a: h == a,
        "MS 2": lambda h, a: h < a,
    }.get(value)


def _goals_pred(value: str) -> ScorePred:
    if value == "2.5 ÜST":
        return lambda h, a: h + a > 2.5
    if value == "2.5 ALT":
        return lambda h, a: h + a < 2.5
    return None


def _btts_pred(value: str) -> ScorePred:
    if value == "KG VAR":
        return lambda h, a: h > 0 and a > 0
    if value == "KG YOK":
        return lambda h, a: h == 0 or a == 0
    return None


def _consistent_score(m: list[list[float]], preds: list[ScorePred]) -> tuple[int, int]:
    """Verilen kararların hepsine uyan en olası skor; yoksa sondaki koşul bırakılarak tekrar."""
    cells = [(x, y) for x in range(len(m)) for y in range(len(m[x]))]
    active = [p for p in preds if p is not None]
    while True:
        ok = [c for c in cells if all(p(*c) for p in active)]
        if ok and sum(m[x][y] for x, y in ok) > 0:
            return max(ok, key=lambda c: m[c[0]][c[1]])
        if not active:
            return max(cells, key=lambda c: m[c[0]][c[1]])
        active.pop()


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


# --- Senaryo simülasyonu ve model denetimi ------------------------------------------------------


def _joint(m: list[list[float]], rh: float, ra: float) -> list[tuple[int, int, int, int, float]]:
    """İlk yarı (x, y) ve maç sonu (h, a) ortak dağılımı: her gol bağımsız olarak ``r``
    olasılıkla ilk yarıya düşer (İY modeli ile aynı binom inceltme)."""
    cells = []
    for h, row in enumerate(m):
        bh = _binom(h, rh)
        for a, p in enumerate(row):
            if p <= 1e-12:
                continue
            ba = _binom(a, ra)
            for x, px in enumerate(bh):
                for y, py in enumerate(ba):
                    cells.append((h, a, x, y, p * px * py))
    return cells


def _chance(p: float) -> str:
    """Yüzdesiz sıklık: "≈ 5 maçta 1" ya da "10 maçta 6"."""
    if p >= 0.5:
        return f"10 maçta {round(p * 10)}"
    return f"≈ {max(2, round(1 / p))} maçta 1" if p > 0 else "çok düşük"


# Gerçek veride (7 lig, 907 görülmemiş maç, docs/18 §16) olasılığı gerçekle uyumlu çıkan yarı
# seçimleri. 2Y sonucu bilerek yok: model orada fazla emin (%45 dedi, %39 tuttu).
def half_extras(m: list[list[float]], rh: float, ra: float) -> list[dict[str, Any]]:
    """İY sonucu, İY/MS, İY KG Var, 2Y KG Var: modelin adil oranı ve tutma sıklığı.

    Oranı yüksekten düşüğe sıralı (yüksek oran = seyrek tutar; kartta ikisi yan yana yazılır)."""
    cells = _joint(m, rh, ra)

    def r(a: int, b: int) -> str:
        return "1" if a > b else "X" if a == b else "2"

    iy: dict[str, float] = {"1": 0.0, "X": 0.0, "2": 0.0}
    htft: dict[str, float] = {}
    kg1 = kg2 = 0.0
    for h, a, x, y, p in cells:
        iy[r(x, y)] += p
        key = f"{r(x, y)}/{r(h, a)}"
        htft[key] = htft.get(key, 0.0) + p
        if x > 0 and y > 0:
            kg1 += p
        if h - x > 0 and a - y > 0:
            kg2 += p
    best_iy = max(iy, key=lambda k: iy[k])
    best_htft = max(htft, key=lambda k: htft[k])
    picks = [
        ("İY KG Var", kg1),
        ("2Y KG Var", kg2),
        (f"İY/MS {best_htft}", htft[best_htft]),
        (f"İY {best_iy}", iy[best_iy]),
    ]
    out = [
        {"label": label, "odds": round(1 / p, 2), "chance": _chance(p)}
        for label, p in picks
        if p > 0.02
    ]
    return sorted(out, key=lambda e: -float(e["odds"]))


def _word(p: float) -> str:
    return "yüksek" if p >= 0.6 else "orta" if p >= 0.35 else "düşük"


def scenarios(m: list[list[float]], split: tuple[float, float], fav: str) -> list[dict[str, str]]:
    """Koşullu senaryolar (aynı ortak dağılımdan, kesin hesap): o durum gerçekleşirse maç
    nasıl biter? Sonuçlar sözle verilir; olasılık tablosu gösterilmez."""
    cells = _joint(m, *split)
    out: list[dict[str, str]] = []

    def cond(pred: Any) -> tuple[float, list[tuple[int, int, int, int, float]]]:
        sel = [c for c in cells if pred(c)]
        return sum(c[4] for c in sel), sel

    def ft_result(sel: list[tuple[int, int, int, int, float]], total: float) -> str:
        r = {"1": 0.0, "X": 0.0, "2": 0.0}
        for h, a, _, _, p in sel:
            r["1" if h > a else "X" if h == a else "2"] += p / total
        best = max(r, key=lambda k: r[k])
        return f"en olası sonuç MS {best}"

    w, sel = cond(lambda c: c[2] == 0 and c[3] == 0)
    if w > 0.02:
        under = sum(c[4] for c in sel if c[0] + c[1] < 2.5) / w
        out.append({
            "name": "İlk yarı golsüz biterse",
            "text": f"{ft_result(sel, w)}; maçın 2.5 altında kalma eğilimi {_word(under)}.",
        })  # fmt: skip
    w, sel = cond(lambda c: c[2] + c[3] >= 2)
    if w > 0.02:
        over = sum(c[4] for c in sel if c[0] + c[1] > 2.5) / w
        out.append({
            "name": "İlk yarıda 2+ gol olursa (erken goller)",
            "text": f"{ft_result(sel, w)}; maçın 2.5 üst bitme eğilimi {_word(over)}.",
        })  # fmt: skip
    if fav in ("home", "away"):
        sign = 1 if fav == "home" else -1  # favorinin bakış açısından fark
        w, sel = cond(lambda c: sign * (c[2] - c[3]) < 0)
        if w > 0.02:
            pw = sum(c[4] for c in sel if sign * (c[0] - c[1]) > 0) / w
            pn = sum(c[4] for c in sel if sign * (c[0] - c[1]) >= 0) / w
            side = "Ev sahibi" if fav == "home" else "Deplasman"
            out.append({
                "name": f"Favori ({side}) ilk yarıda geriye düşerse",
                "text": f"maçı çevirme şansı {_word(pw)}, en az beraberlik şansı {_word(pn)}.",
            })  # fmt: skip
    return out


UNSIMULATED = [
    "Kırmızı kart ve penaltı (olay verisi yok)",
    "Ana oyuncunun eksikliği (kadro verisi yok)",
    "Taktik değişikliği (taktik verisi yok)",
    "Hava koşulları (hava verisi yok)",
]

MODEL_NAMES = {
    "dixon_coles": "Dixon-Coles", "poisson": "Poisson", "elo_logit": "Elo",
    "logistic": "Lojistik regresyon", "lightgbm": "LightGBM",
}  # fmt: skip


def model_audit(
    component_probs: dict[str, Any] | None, weights: dict[str, Any] | None
) -> dict[str, Any]:
    """Model çatışma denetimi: her modelin favorisi, ağırlığı ve modeller arası en büyük fark."""
    comps = {k: v for k, v in (component_probs or {}).items() if isinstance(v, dict)}
    if not comps:
        return {"models": [], "level": "veri yok", "note": "Bileşen model çıktısı kaydedilmemiş."}
    rows: list[dict[str, Any]] = []
    for name, probs in comps.items():
        fav = max(("home", "draw", "away"), key=lambda k: float(probs.get(k, 0)))
        rows.append({
            "model": MODEL_NAMES.get(name, name),
            "pick": LETTER[fav],
            "weight": round(float((weights or {}).get(name, 0.0)), 3),
        })  # fmt: skip
    spread = max(
        max(float(p.get(k, 0)) for p in comps.values())
        - min(float(p.get(k, 0)) for p in comps.values())
        for k in ("home", "draw", "away")
    )
    picks = {r["pick"] for r in rows}
    level = "yüksek" if spread >= 0.15 or len(picks) > 1 else "orta" if spread >= 0.08 else "düşük"
    lead = max(rows, key=lambda r: r["weight"])
    note = (
        "Modeller aynı sonucu öne çıkarıyor."
        if len(picks) == 1
        else f"Modeller farklı sonuçları öne çıkarıyor; en yüksek ağırlıklı model "
        f"({lead['model']}) MS {lead['pick']} diyor. Ağırlıklar test dönemindeki başarıya göre "
        "belirlenir."
    )
    return {"models": rows, "level": level, "note": note}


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
    component_probs: dict[str, Any] | None = None,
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
            "risk": "YÜKSEK",
            "scenarios": [],
            "extras": [],
            "unsimulated": UNSIMULATED,
            "model_audit": model_audit(component_probs, components),
            "play": False,
            "decisions": {k: dict(skipped) for k in DECISION_LINES},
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
    cand_ = Candidate(0, fixture_id, probs, reliability, {})
    pick = strongest_pick(cand_, BANKO_CODES)
    candidate: dict[str, Any] | None = None
    if pick is None or pick.probability < BANKO_MIN_P:
        banko = line(ELE, "Maç sonucunda banko olacak kadar güçlü favori yok.")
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

    # MAÇ SONUCU (1/X/2) ve EN GÜÇLÜ BAHİS (banko olmasa da).
    res = _result(m)
    fav_letter = max(res, key=lambda k: res[k])
    result = (
        line(f"MS {fav_letter}")
        if res[fav_letter] >= RESULT_MIN_P
        else line(ELE, "Maç sonucunda belirgin favori yok.")
    )
    result["pick"] = fav_letter
    goals = strongest_pick(cand_, GOAL_CODES)
    best = (
        pick
        if pick is not None and pick.probability >= BEST_BET_MIN_P
        else goals
        if goals is not None and goals.probability >= GOALS_BEST_MIN_P
        else None
    )
    if best is not None:
        best_bet = line(best.market.label)
        best_bet["market"], best_bet["pick"] = best.market.code, best.market.pick
    else:
        best_bet = line(ELE, "Hiçbir bahis türünde güçlü tercih yok.")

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
    else:
        total = line(ELE, "2.5 gol çizgisinde net eğilim yok.")

    # 2) DİREKT SKOR: kartın diğer kararlarıyla UYUMLU en olası skor (tek skor; alternatif yok).
    #    Kullanıcı: "MS 1 diyor, skor 1-1 diyor; mantıksız". Tek başına en olası skor çoğu zaman
    #    1-1'dir (beraberlik olasılığı az hücrede toplanır); skor artık MS, 2.5 ve KG kararının
    #    içinden seçilir. Kısıtlar birlikte sağlanamazsa en düşük öncelikli olan bırakılır.
    i, j = _consistent_score(
        m,
        [
            _result_pred(result["value"]),
            _goals_pred(total["value"]),
            _btts_pred(btts["value"]),
        ],
    )
    score = line(f"{i}-{j}")
    score["home"], score["away"] = i, j

    # 4–5) İLK YARI / İKİNCİ YARI: yalnızca ilk yarı modeli testten geçtiyse.
    sims: list[dict[str, str]] = []
    extras: list[dict[str, Any]] = []
    if has_half:
        rh, ra = float(fh["split"]["home"]), float(fh["split"]["away"])  # type: ignore[index]
        htm = _thin(m, rh, ra)
        v1, r1 = _half_call(htm, "İY")
        v2, r2 = _half_call(_thin(m, 1 - rh, 1 - ra), "2Y")
        first_half, second_half = line(v1, r1), line(v2, r2)
        # İY skoru da İY kararıyla ve maç skoruyla uyumlu (ilk yarı golü maç golünü geçemez).
        x, y = _consistent_score(
            htm,
            [
                _result_pred(v1.replace("İY", "MS", 1) if v1 != ELE else ELE),
                lambda x, y: x <= i and y <= j,
            ],
        )
        first_half_score = line(f"İY {x}-{y}")
        first_half_score["home"], first_half_score["away"] = x, y
        fav_key = {"1": "home", "X": "draw", "2": "away"}[fav_letter]
        sims = scenarios(m, (rh, ra), fav_key)
        extras = half_extras(m, rh, ra)
    else:
        why = "İlk yarı modeli bu ligde testten geçmedi; yarı tahmini verilmiyor."
        first_half, second_half = line(ELE, why), line(ELE, why)
        first_half_score = line(ELE, why)

    play = banko["value"] != ELE
    if not play and not reasons:
        reasons.append(banko["reason"] or "Banko seçim yok.")
    verdict = "BANKO" if play else "ADAY" if candidate else "ELE"
    risk = "DÜŞÜK" if play and not conflicts else "ORTA" if play or candidate else "YÜKSEK"
    return {
        "version": VERSION,
        "verdict": verdict,
        "candidate": candidate,
        "summary": summary(features, one_x_two, similar, traits),
        "risk": risk,
        "scenarios": sims,
        "extras": extras,
        "unsimulated": UNSIMULATED,
        "model_audit": model_audit(component_probs, components),
        "play": play,
        "decisions": {
            "banko": banko,
            "result": result,
            "score": score,
            "first_half_score": first_half_score,
            "btts": btts,
            "first_half": first_half,
            "second_half": second_half,
            "total": total,
            "best_bet": best_bet,
        },
        "play_reasons": reasons if not play else [],
        "coverage": cov,
        "contradictions": conflicts,
    }


DECISION_LINES = (
    "banko", "result", "score", "first_half_score", "btts", "first_half", "second_half",
    "total", "best_bet",
)  # fmt: skip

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
    sc = d["score"]
    # ELE (yayımlanmamış) kayıtta skor yok → sayılmaz. (v3'te ıska sayılıyordu; denetim bulgusu.)
    out["score"] = None if sc["value"] == ELE else (sc.get("home") == h and sc.get("away") == a)
    r = d.get("result") or {"value": ELE}
    out["result"] = None if r["value"] == ELE else _hit(r["pick"], h, a)
    bb = d.get("best_bet") or {"value": ELE}
    out["best_bet"] = (
        None
        if bb["value"] == ELE
        else bool(market(bb["market"], bb["pick"]).predicate(h, a, -1, -1))
    )
    fhs = d.get("first_half_score") or {"value": ELE}
    out["first_half_score"] = (
        None if fhs["value"] == ELE or ht is None else (fhs["home"], fhs["away"]) == tuple(ht)
    )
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
