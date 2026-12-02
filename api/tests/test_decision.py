"""A–Z protokolü karar katmanı: yedi karar, ELE kuralı, kapsam, çapraz kontrol, sonuç takibi."""

from __future__ import annotations

from typing import Any

import pytest

from coupon_support import first_half, markets, pois
from mi_api.predictions import decision as protocol

GOOD_DQ = {"home_history": 40, "away_history": 38, "xg_coverage": 0.0, "lineups_known": False}
FEATURES = {"h_rest_days": 6.0, "a_rest_days": 4.0, "d_ppg_5": 0.6, "h_ppg_5": 2.2, "a_ppg_5": 1.0}


def _decide(probs: dict[str, Any] | None, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "status": "published",
        "probabilities": probs,
        "reliability": "medium",
        "features": FEATURES,
        "data_quality": GOOD_DQ,
        "model_agreement": 0.05,
        "abstain_reasons": [],
        "components": {"dixon_coles": 0.7, "lightgbm": 0.3},
        "referee": "Hakem Adı",
    }
    args.update(kw)
    return protocol.decide(**args)


def test_strong_favourite_gives_all_seven_decisions() -> None:
    probs = {**markets(2.6, 0.5), "first_half": first_half(2.6, 0.5)}
    d = _decide(probs)
    dec = d["decisions"]
    assert d["play"] is True and d["play_reasons"] == []
    assert dec["banko"]["value"] == "Maç sonucu: 1" and dec["banko"]["market"] == "1x2"
    assert dec["score"]["value"] in ("2-0", "1-0", "3-0")
    assert dec["btts"]["value"] == "KG YOK"
    assert dec["first_half"]["value"].startswith("İY ") and dec["second_half"]["value"].startswith(
        "2Y "
    )
    # 2.5 çizgisi eşiğe yakın: 1.5 Üst / 3.5 Alt gibi yedek çizgi verilmez (sürüm 4).
    assert dec["total"]["value"] == protocol.ELE and "2.5" in dec["total"]["reason"]
    # Kapsam: kaynakta olmayan veri "yok" olarak işaretlenir, uydurulmaz.
    cov = {c["key"]: c for c in d["coverage"]}
    assert [c["key"] for c in d["coverage"]] == list("ABCDEFGHIJKLMN")
    assert (
        cov["B"]["status"] == "yok" and cov["C"]["status"] == "yok" and cov["I"]["status"] == "yok"
    )
    assert cov["A"]["status"] == "var" and cov["D"]["status"] == "var"
    assert cov["G"]["status"] == "kısmi" and "Hakem Adı" in cov["G"]["note"]
    # Kullanıcıya yüzde gösterilmez.
    assert "%" not in str(d["decisions"]) and "%" not in str(d["coverage"])


def test_second_half_matches_independent_poisson() -> None:
    """2. yarı dağılımı (binom inceltmenin tümleyeni) = bağımsız Poisson((1−r)λ) türetmesi."""
    lam, mu, r = 1.8, 1.1, (0.45, 0.42)
    m = protocol._matrix(markets(lam, mu))
    assert m is not None
    sh = protocol._thin(m, 1 - r[0], 1 - r[1])
    ref = [
        [pois((1 - r[0]) * lam, x) * pois((1 - r[1]) * mu, y) for y in range(11)] for x in range(11)
    ]
    for x in range(4):
        for y in range(4):
            assert sh[x][y] == pytest.approx(ref[x][y], abs=2e-3)


def test_ele_rules() -> None:
    probs = {**markets(2.6, 0.5), "first_half": first_half(2.6, 0.5)}
    # N: çekirdek veri eksik → banko yok, maç ELE.
    thin = _decide(probs, data_quality={**GOOD_DQ, "away_history": 4})
    assert thin["play"] is False and thin["decisions"]["banko"]["value"] == protocol.ELE
    assert "geçmiş maç" in thin["play_reasons"][0]
    # Düşük güvenilirlik → ELE.
    assert _decide(probs, reliability="low")["play"] is False
    # Dengeli maç: banko eşiği geçilmez → ELE; İY modeli yoksa yarılar ELE.
    even = _decide(markets(1.3, 1.25))
    assert even["play"] is False and even["decisions"]["first_half"]["value"] == protocol.ELE
    assert "testten geçmedi" in even["decisions"]["second_half"]["reason"]
    # Çekimser kayıt: tüm satırlar ELE ve nedeni.
    abst = _decide(None, status="abstained", abstain_reasons=[{"code": "x", "message": "Veri yok"}])
    assert all(v["value"] == protocol.ELE for v in abst["decisions"].values())
    assert abst["play_reasons"] == ["Veri yok"]


def test_contradictions_block_play() -> None:
    """L: form ile model ters + çok gol atıp çok yiyen takım → çelişki; birden fazlası ELE."""
    probs = {**markets(2.6, 0.5), "first_half": first_half(2.6, 0.5)}
    feats = {**FEATURES, "d_ppg_5": -1.2, "h_gf_5": 2.4, "h_ga_5": 1.8}
    d = _decide(probs, features=feats, model_agreement=0.15)
    assert len(d["contradictions"]) >= 2 and d["play"] is False
    assert "çelişiyor" in d["play_reasons"][0]


def test_evaluate_results() -> None:
    probs = {**markets(2.6, 0.5), "first_half": first_half(2.6, 0.5)}
    d = _decide(probs)
    h, a = d["decisions"]["score"]["home"], d["decisions"]["score"]["away"]
    res = protocol.evaluate(d, (h, a), (min(h, 1), 0))
    assert res["score"] is True and res["btts"] is (h == 0 or a == 0)
    assert set(res) == {
        "banko", "candidate", "result", "score", "first_half_score", "btts",
        "first_half", "second_half", "total", "best_bet",
    }  # fmt: skip
    assert protocol._hit("2.5 ÜST", 2, 1) is True and protocol._hit("İY X", 0, 0) is True
    assert protocol._hit("2Y 1.5 ALT", 1, 0) is True and protocol._hit("1.5 ÜST", 1, 0) is False
    even = _decide(markets(1.3, 1.25))
    assert protocol.evaluate(even, (1, 1), None)["banko"] is None  # ELE sayılmaz
    # Yayımlanmamış (çekimser) kayıtta skor yok: ıska sayılmaz (sürüm 3'te sayılıyordu).
    abst = _decide(None, status="abstained", abstain_reasons=[{"code": "x", "message": "Veri yok"}])
    assert protocol.evaluate(abst, (1, 0), None)["score"] is None


def test_verdict_levels_and_summary() -> None:
    """KARAR: BANKO / ADAY / ELE; kısa gerekçe yüzdesiz, benzer maç ve takım hafızasıyla."""
    probs = {**markets(2.6, 0.5), "first_half": first_half(2.6, 0.5)}
    sim = {"n": 40, "home_won": 27, "drawn": 8, "away_won": 5, "over25": 22, "strength": "güçlü"}
    traits = {"home": [{"key": "lead_hold", "text": "Önde olduğu maçları koruyor.", "n": 12}]}
    d = _decide(probs, similar=sim, traits=traits, features={**FEATURES, "elo_diff": 180.0})
    assert d["verdict"] == "BANKO" and d["candidate"] is None
    text = " ".join(d["summary"])
    assert "Benzer koşullardaki 40 geçmiş maç" in text and "Ev sahibi: Önde" in text
    assert "ev sahibi lehine" in text and "%" not in text
    # Banko eşiğinin altında ama ≥ aday eşiği: ADAY (aday seçim ayrıca sayılır).
    mid = _decide(markets(1.9, 0.9))  # ev sahibi ≈ 0,61: banko eşiğinin (0,65) altı
    assert mid["verdict"] == "ADAY" and mid["candidate"]["value"] == "Maç sonucu: 1"
    assert mid["decisions"]["banko"]["value"] == protocol.ELE
    assert "aday seçim" in mid["decisions"]["banko"]["reason"]
    # Aday eşiğinin de altında: ELE.
    assert _decide(markets(1.3, 1.25))["verdict"] == "ELE"
    # Sonuç takibi aday seçimi ayrıca sayar (2-1: ev sahibi kazandı).
    assert protocol.evaluate(mid, (2, 1), None)["candidate"] is True
    # Zayıf benzerlik kanıtı açıkça yazılır.
    weak = _decide(probs, similar={**sim, "n": 12, "strength": "zayıf"})
    assert "zayıf kanıt" in " ".join(weak["summary"])


def test_v3_score_candidates_scenarios_and_model_audit() -> None:
    """Sürüm 3: maç sonucu, skor adayları, İY skoru, en güçlü bahis, risk, senaryolar, model denetimi."""
    probs = {**markets(2.2, 0.8), "first_half": first_half(2.2, 0.8)}
    comps = {
        "dixon_coles": {"home": 0.62, "draw": 0.22, "away": 0.16},
        "lightgbm": {"home": 0.41, "draw": 0.30, "away": 0.29},
    }
    d = _decide(probs, component_probs=comps, components={"dixon_coles": 0.7, "lightgbm": 0.3})
    dec = d["decisions"]
    assert dec["result"]["value"] == "MS 1" and dec["best_bet"]["value"] != protocol.ELE
    assert "score_alternatives" not in d  # sürüm 4: tek skor, alternatif yok
    assert dec["first_half_score"]["value"].startswith("İY ")
    assert d["risk"] in ("DÜŞÜK", "ORTA", "YÜKSEK")
    names = [s["name"] for s in d["scenarios"]]
    assert "İlk yarı golsüz biterse" in names and any("geriye düşerse" in n for n in names)
    assert all("%" not in s["text"] for s in d["scenarios"])
    assert any("Kırmızı kart" in u for u in d["unsimulated"])  # simüle edilmeyen: veri yok
    audit = d["model_audit"]
    assert {m["model"] for m in audit["models"]} == {"Dixon-Coles", "LightGBM"}
    assert audit["level"] == "yüksek"  # iki model arasında ev sahibi için 0,21 fark
    # Sonuç takibi: skor, maç sonucu, en güçlü bahis, İY skoru.
    h, a = 1, 2
    res = protocol.evaluate(d, (h, a), (0, 0))
    assert res["score"] is False and "score_top3" not in res
    assert res["result"] is False and res["best_bet"] is False
    assert res["first_half_score"] is (dec["first_half_score"]["value"] == "İY 0-0")
    # İY modeli yoksa İY skoru ve senaryolar yok (uydurulmaz).
    no_half = _decide(markets(2.2, 0.8))
    assert no_half["decisions"]["first_half_score"]["value"] == protocol.ELE
    assert no_half["scenarios"] == []


def test_v4_banko_only_from_match_result() -> None:
    """Sürüm 4: banko yalnızca MS; 2.5 / KG en güçlü bahis olabilir ama banko olamaz.

    Gerekçe (denetim, 7 lig, görülmemiş 1.151 maç): MS olasılıkları gerçekle uyumlu; 2.5 ve KG'de
    model aşırı emin. 1.5 Üst, 3.5 Alt ve çifte şans hiçbir otomatik kararda kullanılmaz."""
    goals = _decide(markets(2.4, 2.0))  # bol gollü, dengeli maç
    dec = goals["decisions"]
    assert goals["verdict"] == "ELE" and dec["banko"]["value"] == protocol.ELE
    assert dec["best_bet"]["value"] == "2.5 Üst" and dec["total"]["value"] == "2.5 ÜST"
    for d in (goals, _decide(markets(2.6, 0.5)), _decide(markets(1.9, 0.9))):
        for key in ("banko", "best_bet", "total"):
            assert not any(x in d["decisions"][key]["value"] for x in ("1.5", "3.5", "Çifte"))
    # Yarılar: yalnızca yarı sonucu (0.5 Üst / 1.5 Alt gibi çizgiler yok).
    for lam, mu in ((2.6, 0.5), (1.3, 1.25), (2.4, 2.0), (0.9, 0.8)):
        half = _decide({**markets(lam, mu), "first_half": first_half(lam, mu)})["decisions"]
        for key in ("first_half", "second_half"):
            assert half[key]["value"] in (
                protocol.ELE,
                *(f"{p} {r}" for p in ("İY", "2Y") for r in "1X2"),
            )
    strong = _decide(markets(2.6, 0.5))
    assert strong["risk"] == "DÜŞÜK" and strong["decisions"]["best_bet"]["value"] == "Maç sonucu: 1"
    assert _decide(markets(1.3, 1.25))["risk"] == "YÜKSEK"


def test_score_consistent_with_result_and_goals() -> None:
    """Kullanıcı: "MS 1 diyor, skor 1-1 diyor; mantıksız". Tek başına en olası skor 1-1 olsa da
    gösterilen skor kartın MS / 2.5 / KG kararlarıyla uyumlu olur (gerçek veride isabet düşmedi:
    1.151 maçta 124 → 130)."""
    probs = markets(1.7, 1.1)
    m = protocol._matrix(probs)
    assert m is not None
    plain = max(((x, y) for x in range(11) for y in range(11)), key=lambda c: m[c[0]][c[1]])
    assert plain == (1, 1)  # tek başına en olası skor beraberlik
    d = _decide(probs)
    dec = d["decisions"]
    assert dec["result"]["value"] == "MS 1"
    h, a = dec["score"]["home"], dec["score"]["away"]
    assert h > a  # MS 1 ile uyumlu
    if dec["total"]["value"] == "2.5 ÜST":
        assert h + a > 2
    if dec["btts"]["value"] == "KG VAR":
        assert h > 0 and a > 0
    # Her durumda: skor, MS kararıyla çelişmez (rastgele birkaç maç tipi).
    for lam, mu in ((2.6, 0.5), (0.7, 2.0), (1.3, 1.25), (2.4, 2.0), (1.5, 1.1)):
        full = {**markets(lam, mu), "first_half": first_half(lam, mu)}
        x = _decide(full)["decisions"]
        sh, sa = x["score"]["home"], x["score"]["away"]
        r = x["result"]["value"]
        assert r == protocol.ELE or {"MS 1": sh > sa, "MS X": sh == sa, "MS 2": sh < sa}[r]
        if x["first_half_score"]["value"] != protocol.ELE:
            fx, fy = x["first_half_score"]["home"], x["first_half_score"]["away"]
            assert fx <= sh and fy <= sa  # ilk yarı golü maç golünü geçmez


def test_half_extras_odds_and_chance() -> None:
    """Kullanıcı: "İY KG Var, 2Y KG Var gibi yüksek oranlılar da görünsün". Her seçim modelin adil
    oranı ve yüzdesiz tutma sıklığıyla verilir; 2Y sonucu (gerçek veride aşırı emin) verilmez."""
    probs = {**markets(1.6, 1.2), "first_half": first_half(1.6, 1.2)}
    d = _decide(probs)
    ex = d["extras"]
    labels = [e["label"] for e in ex]
    assert "İY KG Var" in labels and "2Y KG Var" in labels
    assert any(lb.startswith("İY/MS ") for lb in labels) and any(
        lb.startswith("İY ") and "/" not in lb and "KG" not in lb for lb in labels
    )
    assert not any(lb.startswith(("2Y 1", "2Y X", "2Y 2")) for lb in labels)
    odds = [e["odds"] for e in ex]
    assert odds == sorted(odds, reverse=True) and all(o > 1 for o in odds)
    assert all("maçta" in e["chance"] and "%" not in e["chance"] for e in ex)
    # İY KG Var: iki takımın da ilk yarıda gol atması — tutarlılık: KG Var (maç) olasılığından az.
    kg_iy = next(e for e in ex if e["label"] == "İY KG Var")
    assert kg_iy["odds"] > 1 / probs["btts"]["yes"]
    # İY modeli yoksa ek seçim yok (uydurulmaz).
    assert _decide(markets(1.6, 1.2))["extras"] == []
