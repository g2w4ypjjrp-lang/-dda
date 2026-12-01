"""Kupon motoru: ortak olasılık matematiği, Monte Carlo doğrulaması, profiller (veritabanı yok)."""

from __future__ import annotations

import math

import pytest

from mi_api.coupons.engine import (
    STRONG_PICKS,
    Candidate,
    CouponError,
    Leg,
    build,
    build_target,
    evaluate,
    fixture_joint,
    joint_probability,
    market,
    risk_text,
    simulate,
)


def poisson_matrix(lam: float, mu: float, g: int = 10) -> list[list[float]]:
    ph = [math.exp(-lam) * lam**k / math.factorial(k) for k in range(g + 1)]
    pa = [math.exp(-mu) * mu**k / math.factorial(k) for k in range(g + 1)]
    m = [[x * y for y in pa] for x in ph]
    total = sum(map(sum, m))
    return [[v / total for v in row] for row in m]


def probs(lam: float, mu: float) -> dict[str, object]:
    m = poisson_matrix(lam, mu)
    home = sum(m[i][j] for i in range(11) for j in range(11) if i > j)
    draw = sum(m[i][i] for i in range(11))
    return {"score_matrix": m, "1x2": {"home": home, "draw": draw, "away": 1 - home - draw}}


def test_same_match_legs_use_joint_distribution() -> None:
    p = probs(1.8, 0.9)
    m = p["score_matrix"]
    home, over = market("1x2", "home"), market("total", "over_2.5")
    joint = fixture_joint([Leg(1, home, p), Leg(1, over, p)])
    manual = sum(m[i][j] for i in range(11) for j in range(11) if i > j and i + j > 2)  # type: ignore[index]
    assert joint == pytest.approx(manual)
    naive = fixture_joint([Leg(1, home, p)]) * fixture_joint([Leg(1, over, p)])
    assert joint != pytest.approx(naive, abs=1e-3)  # bağımsız sayılsaydı yanlış olurdu
    # Çelişen seçimler: 1 ve 2 aynı anda olamaz.
    assert fixture_joint([Leg(1, home, p), Leg(1, market("1x2", "away"), p)]) == 0.0


def test_markets_partition_and_complement() -> None:
    p = probs(1.4, 1.2)
    one = lambda c, k: fixture_joint([Leg(1, market(c, k), p)])  # noqa: E731
    assert one("1x2", "home") + one("1x2", "draw") + one("1x2", "away") == pytest.approx(1.0)
    assert one("double_chance", "1X") == pytest.approx(one("1x2", "home") + one("1x2", "draw"))
    assert one("total", "over_2.5") + one("total", "under_2.5") == pytest.approx(1.0)
    assert one("btts", "yes") + one("btts", "no") == pytest.approx(1.0)


def test_different_matches_multiply_and_monte_carlo_agrees() -> None:
    legs = [
        Leg(1, market("1x2", "home"), probs(1.9, 0.8)),
        Leg(2, market("total", "over_1.5"), probs(1.5, 1.3)),
        Leg(2, market("btts", "yes"), probs(1.5, 1.3)),
        Leg(3, market("double_chance", "X2"), probs(1.1, 1.2)),
    ]
    exact = joint_probability(legs)
    expected = fixture_joint(legs[:1]) * fixture_joint(legs[1:3]) * fixture_joint(legs[3:])
    assert exact == pytest.approx(expected)
    ev = evaluate(legs)
    assert ev.converged
    assert [s.n for s in ev.simulations] == [10_000, 50_000]
    for s in ev.simulations:
        assert abs(s.p - exact) < 4 * s.std_error
    assert simulate(legs, 10_000, seed=42) == simulate(legs, 10_000, seed=42)  # tekrar üretilebilir
    d = ev.as_dict()
    assert d["one_in"] == pytest.approx(1 / exact, abs=0.1)


def test_fallback_without_matrix() -> None:
    old = {
        "1x2": {"home": 0.5, "draw": 0.3, "away": 0.2},
        "over_under": {"2.5": {"over": 0.4, "under": 0.6}},
    }
    assert fixture_joint([Leg(1, market("total", "under_2.5"), old)]) == 0.6
    with pytest.raises(CouponError) as err:
        fixture_joint(
            [Leg(1, market("1x2", "home"), old), Leg(1, market("total", "over_2.5"), old)]
        )
    assert err.value.code == "joint_unavailable"
    assert simulate([Leg(1, market("1x2", "home"), old)], 20_000).p == pytest.approx(0.5, abs=0.02)


def test_unknown_market_and_empty() -> None:
    with pytest.raises(CouponError):
        market("1x2", "maybe")
    with pytest.raises(CouponError):
        joint_probability([])


def _cands() -> list[Candidate]:
    return [
        Candidate(1, 101, probs(2.4, 0.5), "high"),
        Candidate(2, 102, probs(1.3, 1.2), "medium"),
        Candidate(3, 103, probs(0.7, 2.0), "medium"),
        Candidate(4, 104, probs(1.5, 1.5), "low"),
    ]


def test_profiles_respect_probability_bands_and_reliability() -> None:
    cands = [*_cands(), Candidate(5, 105, probs(2.3, 1.9), "medium")]  # bol gollü maç
    low = build(cands, profile="low", size=2)
    assert len({p.candidate.fixture_id for p in low}) == 2  # maç başına tek seçim
    assert all(p.probability >= 0.70 for p in low)
    assert all(p.candidate.reliability != "low" for p in low)
    # Otomatik seçim yalnızca MS / 2.5 Alt-Üst / KG (1.5 Üst, 3.5 Alt, çifte şans yok).
    high = build(cands, profile="high", size=3)
    assert all(0.38 <= p.probability <= 0.62 for p in high)
    for p in [*low, *high]:
        assert (p.market.code, p.market.pick) in STRONG_PICKS
    only_totals = build(cands, profile="low", size=1, markets=frozenset({"total"}))
    assert only_totals[0].market.label == "2.5 Üst"
    with pytest.raises(CouponError) as err:
        build(cands, profile="low", size=4)
    assert err.value.code == "insufficient_candidates"


def test_risk_text() -> None:
    text = risk_text(0.25, 3, "medium")
    assert "%25.0" in text and "4.0" in text and "orta" in text and "kesin sonuç değildir" in text


# --- İlk yarı ------------------------------------------------------------------------------------


def ht_probs(lam: float, mu: float) -> dict[str, object]:
    from coupon_support import first_half

    return {**probs(lam, mu), "first_half": first_half(lam, mu)}


def test_first_half_joint_matches_independent_halves() -> None:
    """Motorun binom inceltmesi, iki bağımsız yarı Poisson'u türetmesiyle aynı sonucu vermeli."""
    from coupon_support import pois

    lam, mu, r = 1.7, 1.1, (0.45, 0.42)
    p = ht_probs(lam, mu)
    fh = p["first_half"]
    assert isinstance(fh, dict)
    stored = lambda c, k: fixture_joint([Leg(1, market(c, k), p)])  # noqa: E731
    m = p["score_matrix"]
    # Tek İY seçimi kayıttan okunur; aynı değeri matristen tam hesaplayınca da bulmalıyız.
    for code, pick in (("ht_1x2", "home"), ("ht_total", "over_0.5"), ("ht_ft", "X/1")):
        exact = fixture_joint([Leg(1, market(code, pick), p), Leg(1, market(code, pick), p)])
        assert exact == pytest.approx(stored(code, pick), abs=2e-4)
    # Bağımsız türetme 10 golde kesildiği için toplam 1'den ~2e-6 eksik olabilir.
    assert sum(stored("ht_ft", f"{a}/{b}") for a in "1X2" for b in "1X2") == pytest.approx(
        1, abs=1e-5
    )

    # İY 1 ve MS 2.5 Üst birlikte: bağımsız yarılarla elle (iki yarının toplamı üzerinden).
    manual = 0.0
    for x in range(8):
        for y in range(x):
            for u in range(10):
                for v in range(10):
                    if x + u + y + v > 2.5:
                        manual += (
                            pois(r[0] * lam, x) * pois(r[1] * mu, y)
                            * pois((1 - r[0]) * lam, u) * pois((1 - r[1]) * mu, v)
                        )  # fmt: skip
    joint = fixture_joint(
        [Leg(1, market("ht_1x2", "home"), p), Leg(1, market("total", "over_2.5"), p)]
    )
    assert joint == pytest.approx(manual, abs=2e-4)
    assert joint != pytest.approx(stored("ht_1x2", "home") * stored("total", "over_2.5"), abs=5e-3)
    # Çelişki: İY/MS 1/1 ve MS 2 aynı anda olamaz.
    assert (
        fixture_joint([Leg(1, market("ht_ft", "1/1"), p), Leg(1, market("1x2", "away"), p)]) == 0.0
    )
    assert m is not None


def test_first_half_monte_carlo_and_unavailable() -> None:
    a, b = ht_probs(1.5, 1.2), ht_probs(1.1, 1.4)
    legs = [
        Leg(1, market("ht_total", "over_0.5"), a),
        Leg(1, market("btts", "yes"), a),
        Leg(2, market("ht_ft", "X/2"), b),
    ]
    ev = evaluate(legs)
    assert ev.converged, ev.as_dict()
    # İY modeli yayımlanmamış tahmin: İY seçimi reddedilir, MS seçimleri çalışır.
    closed = {**probs(1.2, 1.0), "first_half": {"available": False, "reasons": ["x"]}}
    with pytest.raises(CouponError) as err:
        fixture_joint([Leg(3, market("ht_1x2", "draw"), closed)])
    assert err.value.code == "market_unavailable"
    with pytest.raises(CouponError):
        fixture_joint(
            [Leg(3, market("ht_1x2", "draw"), closed), Leg(3, market("1x2", "home"), closed)]
        )
    assert fixture_joint([Leg(3, market("1x2", "home"), closed)]) > 0


def test_target_odds_coupon_hits_requested_fair_odds() -> None:
    """Hedef oran (ör. 50 ₺ → 1.000 ₺ = 20 kat): birleşik olasılık ≈ 1/20, seçimler güçlü (~%70)."""
    rates = [(2.6, 0.6), (1.9, 0.8), (1.1, 1.0), (0.8, 1.9), (1.4, 1.3), (2.2, 0.9),
             (1.0, 2.4), (1.6, 0.7), (1.2, 1.5), (2.0, 1.2), (0.9, 0.9), (1.7, 1.1)]  # fmt: skip
    cands = [Candidate(i, 200 + i, probs(lam, mu), "medium") for i, (lam, mu) in enumerate(rates)]
    for target in (5.0, 20.0, 50.0):
        picks = build_target(cands, target=target, max_legs=12)
        fair = 1 / math.prod(p.probability for p in picks)
        assert target / 2 <= fair <= target * 2, (target, fair)
        assert len({p.candidate.fixture_id for p in picks}) == len(picks)  # maç başına tek seçim
    # 20 kat: birkaç güçlü seçim (tek bir "sürpriz" maça yaslanmaz), yalnızca MS / 2.5 / KG.
    picks = build_target(cands, target=20.0, max_legs=12)
    assert len(picks) >= 5 and min(p.probability for p in picks) > 0.5
    assert all((p.market.code, p.market.pick) in STRONG_PICKS for p in picks)
    # Paket sınırı (6 maç): en fazla 6 seçimle hedefe yaklaşılır.
    six = build_target(cands, target=20.0, max_legs=6)
    assert len(six) <= 6 and 10 <= 1 / math.prod(p.probability for p in six) <= 40
    with pytest.raises(CouponError) as err:
        build_target(cands, target=1.1, max_legs=6)
    assert err.value.code == "bad_target"
    with pytest.raises(CouponError):
        build_target([], target=20.0, max_legs=6)
