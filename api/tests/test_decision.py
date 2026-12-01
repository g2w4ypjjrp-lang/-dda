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
    assert dec["banko"]["value"] != protocol.ELE and dec["banko"]["market"] in protocol.BANKO_CODES
    assert dec["score"]["value"] in ("2-0", "1-0", "3-0")
    assert dec["btts"]["value"] == "KG YOK"
    assert dec["first_half"]["value"].startswith("İY ") and dec["second_half"]["value"].startswith(
        "2Y "
    )
    assert dec["total"]["value"] != protocol.ELE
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
        "banko", "candidate", "score", "btts", "first_half", "second_half", "total",
    }  # fmt: skip
    assert protocol._hit("2.5 ÜST", 2, 1) is True and protocol._hit("İY X", 0, 0) is True
    assert protocol._hit("2Y 1.5 ALT", 1, 0) is True and protocol._hit("1.5 ÜST", 1, 0) is False
    even = _decide(markets(1.3, 1.25))
    assert protocol.evaluate(even, (1, 1), None)["banko"] is None  # ELE sayılmaz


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
    mid = _decide(markets(1.6, 1.4))  # en güçlü seçim 1.5 Üst ≈ 0,80
    assert mid["verdict"] == "ADAY" and mid["candidate"]["value"] == "1.5 Üst"
    assert mid["decisions"]["banko"]["value"] == protocol.ELE
    assert "aday seçim" in mid["decisions"]["banko"]["reason"]
    # Aday eşiğinin de altında: ELE.
    assert _decide(markets(1.3, 1.25))["verdict"] == "ELE"
    # Sonuç takibi aday seçimi ayrıca sayar (2-1: 1.5 Üst tuttu).
    assert protocol.evaluate(mid, (2, 1), None)["candidate"] is True
    # Zayıf benzerlik kanıtı açıkça yazılır.
    weak = _decide(probs, similar={**sim, "n": 12, "strength": "zayıf"})
    assert "zayıf kanıt" in " ".join(weak["summary"])
