"""Kupon API'si: üretme, kaydetme (sunucu tarafı olasılık), değiştirilemezlik, sonuçlandırma, yetki."""

from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

import psycopg
import pytest

from conftest import Clock, make_staff, member, new_client, signup_and_login, use
from coupon_support import NOW, markets, poisson_matrix


async def test_generate_requires_login(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    async with new_client(app) as c:
        assert (await c.post("/v1/coupons/generate", json={})).status_code == 401


async def test_generate_draft(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    async with new_client(app) as c:
        await member(c, sql, "kupon@ornek.com")
        r = await c.post(
            "/v1/coupons/generate", json={"date": "2026-11-20", "profile": "balanced", "size": 2}
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["legs"]) == 2 and len({leg["fixture_id"] for leg in d["legs"]}) == 2
        assert all(0.55 <= leg["probability"] <= 0.78 for leg in d["legs"])
        r = await c.post(
            "/v1/coupons/generate", json={"date": "2026-11-20", "profile": "low", "size": 1}
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert all(leg["probability"] >= 0.70 for leg in d["legs"])
        expected = math.prod(leg["probability"] for leg in d["legs"])
        assert d["joint_probability"] == pytest.approx(expected)
        assert d["monte_carlo"]["converged"] is True and [
            x["n"] for x in d["monte_carlo"]["runs"]
        ] == [10_000, 50_000]
        assert (
            d["odds"] is None and "EV" in d["odds_note"] and "garantisi değildir" in d["disclaimer"]
        )
        r = await c.post(
            "/v1/coupons/generate", json={"date": "2026-11-20", "profile": "low", "size": 6}
        )
        assert r.status_code == 422 and r.json()["code"] == "insufficient_candidates"
        # Neden yetersiz olduğu sayılarla ve öneriyle anlatılır.
        assert "maç tarandı" in r.json()["detail"] and "Öneri" in r.json()["detail"]
        # Gün aralığı: önceki gün tek başına boş; iki günlük pencere ertesi günün maçlarını kapsar.
        r = await c.post(
            "/v1/coupons/generate", json={"date": "2026-11-19", "profile": "low", "size": 2}
        )
        assert r.status_code == 422 and "maç yok" in r.json()["detail"]
        r = await c.post(
            "/v1/coupons/generate",
            json={"date": "2026-11-19", "days": 2, "profile": "low", "size": 1},
        )
        assert r.status_code == 200, r.text
        assert r.json()["params"]["days"] == 2
        assert (
            await c.post("/v1/coupons/generate", json={"days": 8, "profile": "low"})
        ).status_code == 422
        r = await c.post("/v1/coupons/generate", json={"profile": "low", "markets": ["korner"]})
        assert r.json()["code"] == "unknown_market"


async def test_save_recomputes_and_is_immutable(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    p = seeded["preds"]
    async with new_client(app) as c:
        await member(c, sql, "kupon@ornek.com")
        body = {
            "legs": [
                {"prediction_id": p[0], "market": "1x2", "pick": "home"},
                {"prediction_id": p[0], "market": "total", "pick": "over_2.5"},
                {"prediction_id": p[1], "market": "double_chance", "pick": "1X"},
            ]
        }
        r = await c.post("/v1/coupons", json=body)
        assert r.status_code == 201, r.text
        coupon = r.json()
        legs = coupon["legs"]
        assert [leg["label"] for leg in legs] == ["Maç sonucu: 1", "2.5 Üst", "Çifte şans: 1X"]
        # Aynı maçtaki iki seçim çarpılmaz; ortak dağılımdan hesaplanır.
        naive = legs[0]["probability"] * legs[1]["probability"] * legs[2]["probability"]
        m = poisson_matrix(2.4, 0.5)
        same = sum(m[i][j] for i in range(11) for j in range(11) if i > j and i + j > 2)
        assert coupon["joint_probability"] == pytest.approx(same * legs[2]["probability"])
        assert coupon["joint_probability"] != pytest.approx(naive, abs=1e-3)
        assert coupon["status"] == "pending"

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql.execute(
                "UPDATE coupons SET joint_probability = 0.99 WHERE id = %s", (coupon["id"],)
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql.execute(
                "UPDATE coupon_legs SET probability = 0.99 WHERE coupon_id = %s", (coupon["id"],)
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql.execute("DELETE FROM coupons WHERE id = %s", (coupon["id"],))

        assert (
            await c.post("/v1/coupons", json={"legs": [body["legs"][0], body["legs"][0]]})
        ).json()["code"] == "duplicate_leg"
        assert (
            await c.post(
                "/v1/coupons",
                json={"legs": [{"prediction_id": p[0], "market": "1x2", "pick": "x"}]},
            )
        ).json()["code"] == "unknown_market"
        listing = (await c.get("/v1/coupons")).json()["items"]
        assert [x["id"] for x in listing] == [coupon["id"]]
    async with new_client(app) as other:
        await member(other, sql, "baska@ornek.com")
        assert (await other.get(f"/v1/coupons/{coupon['id']}")).status_code == 404


async def test_stale_prediction_and_kickoff(
    app: Any, sql: psycopg.Connection[Any], clock: Clock, seeded: dict[str, Any]
) -> None:
    p, fx = seeded["preds"], seeded["fixtures"]
    kickoff = sql.execute(
        "SELECT kickoff_at FROM football_fixtures WHERE id=%s", (fx[0],)
    ).fetchone()[0]
    sql.execute(
        "INSERT INTO ml_predictions (fixture_id, model_version_id, created_at, kickoff_at, status, probabilities, reliability,"
        " features, feature_hash, data_snapshot) VALUES (%s,%s,%s,%s,'published',%s,'medium','{}',%s,'{}')",
        (
            fx[0],
            seeded["version"],
            NOW - timedelta(minutes=10),
            kickoff,
            json.dumps(markets(2.0, 0.8)),
            "c" * 64,
        ),
    )
    async with new_client(app) as c:
        await member(c, sql, "kupon@ornek.com")
        r = await c.post(
            "/v1/coupons", json={"legs": [{"prediction_id": p[0], "market": "1x2", "pick": "home"}]}
        )
        assert r.json()["code"] == "stale_prediction"
        clock.advance(hours=3)  # ilk maç başlıyor
        r = await c.post(
            "/v1/coupons", json={"legs": [{"prediction_id": p[1], "market": "1x2", "pick": "home"}]}
        )
        assert r.status_code == 201
        r = await c.post(
            "/v1/coupons",
            json={"legs": [{"prediction_id": p[1] + 100, "market": "1x2", "pick": "home"}]},
        )
        assert r.json()["code"] == "stale_prediction"


async def test_settlement_and_admin(
    app: Any, sql: psycopg.Connection[Any], clock: Clock, seeded: dict[str, Any]
) -> None:
    p, fx = seeded["preds"], seeded["fixtures"]
    async with new_client(app) as c:
        await member(c, sql, "kupon@ornek.com")
        won = (
            await c.post(
                "/v1/coupons",
                json={
                    "legs": [
                        {"prediction_id": p[0], "market": "1x2", "pick": "home"},
                        {"prediction_id": p[1], "market": "btts", "pick": "yes"},
                    ]
                },
            )
        ).json()
        lost = (
            await c.post(
                "/v1/coupons",
                json={"legs": [{"prediction_id": p[0], "market": "total", "pick": "under_1.5"}]},
            )
        ).json()
        void = (
            await c.post(
                "/v1/coupons",
                json={"legs": [{"prediction_id": p[2], "market": "1x2", "pick": "away"}]},
            )
        ).json()

    sql.execute(
        "UPDATE football_fixtures SET status='finished', status_detail='FT', home_goals=3, away_goals=1, ft_home=3, ft_away=1 WHERE id=%s",
        (fx[0],),
    )
    sql.execute("UPDATE football_fixtures SET status='cancelled' WHERE id=%s", (fx[2],))
    analyst = await make_staff(app, sql, clock, "analist@ornek.com", "ANALYST")
    support = await make_staff(app, sql, clock, "destek@ornek.com", "SUPPORT")
    async with use(analyst.client) as a, use(support.client) as s:
        assert (await s.get("/admin/v1/coupons")).status_code == 200  # SUPPORT: coupons.read
        assert (await s.post("/admin/v1/coupons/settle")).status_code == 403
        assert (await a.post("/admin/v1/coupons/settle")).json() == {"legs": 3, "coupons": 2}
        status = dict(sql.execute("SELECT id, status FROM coupons").fetchall())
        assert status == {won["id"]: "pending", lost["id"]: "lost", void["id"]: "void"}

        sql.execute(
            "UPDATE football_fixtures SET status='finished', status_detail='FT', home_goals=1, away_goals=1, ft_home=1, ft_away=1 WHERE id=%s",
            (fx[1],),
        )
        assert (await a.post("/admin/v1/coupons/settle")).json() == {"legs": 1, "coupons": 1}
        assert (await a.post("/admin/v1/coupons/settle")).json() == {"legs": 0, "coupons": 0}
        summary = (await a.get("/admin/v1/coupons")).json()
        assert summary["counts"] == {"won": 1, "lost": 1, "void": 1}
        assert summary["settled"]["n"] == 2 and summary["settled"]["observed_win_rate"] == 0.5
    assert (
        sql.execute("SELECT status FROM coupons WHERE id=%s", (won["id"],)).fetchone()[0] == "won"
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        sql.execute("UPDATE coupons SET status='lost' WHERE id=%s", (won["id"],))
    actions = [
        r[0]
        for r in sql.execute(
            "SELECT action FROM audit_log WHERE action LIKE 'coupon%%' OR action LIKE 'admin.coupons%%' ORDER BY id"
        )
    ]
    assert actions.count("coupon.created") == 3 and actions.count("admin.coupons_settled") == 3


async def test_coupon_must_precede_kickoff_db(
    sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute(
            "INSERT INTO coupons (created_at, first_kickoff_at, profile, legs_count, joint_probability, evaluation)"
            " VALUES (%s, %s, 'manual', 1, 0.5, '{}')",
            (NOW, NOW - timedelta(minutes=1)),
        )


async def test_first_half_preview_save_and_settle(
    app: Any, sql: psycopg.Connection[Any], clock: Clock, seeded: dict[str, Any]
) -> None:
    p, fx = seeded["preds"], seeded["fixtures"]
    async with new_client(app) as free:
        await signup_and_login(free, "free@ornek.com")
        body = {"legs": [{"prediction_id": p[0], "market": "ht_1x2", "pick": "home"}]}
        r = await free.post("/v1/coupons/preview", json=body)
        assert r.status_code == 403 and r.json()["code"] == "plan_required"
        pred = (await free.get(f"/v1/predictions/fixtures/{fx[0]}")).json()
        assert "first_half" not in pred["probabilities"]  # FREE: İY piyasaları gönderilmez
    async with new_client(app) as c:
        await member(c, sql, "kupon@ornek.com", plan="PRO")
        pred = (await c.get(f"/v1/predictions/fixtures/{fx[0]}")).json()
        fh = pred["probabilities"]["first_half"]
        assert fh["available"] is True and set(fh["ht_ft"]) >= {"1/1", "X/2"}

        legs = [
            {"prediction_id": p[0], "market": "ht_1x2", "pick": "home"},
            {"prediction_id": p[0], "market": "total", "pick": "over_2.5"},
        ]
        r = await c.post("/v1/coupons/preview", json={"legs": legs})
        assert r.status_code == 200, r.text
        prev = r.json()
        single = [leg["probability"] for leg in prev["legs"]]
        # Aynı maçta İY 1 ile 2.5 Üst pozitif ilişkili: birleşik > çarpım.
        assert prev["joint_probability"] > single[0] * single[1]
        assert prev["monte_carlo"]["converged"] is True
        assert sql.execute("SELECT count(*) FROM coupons").fetchone()[0] == 0  # önizleme kaydetmez

        r = await c.post(
            "/v1/coupons/preview",
            json={"legs": [{"prediction_id": p[3], "market": "ht_1x2", "pick": "draw"}]},
        )
        assert r.status_code == 422 and r.json()["code"] == "market_unavailable"

        saved = await c.post(
            "/v1/coupons",
            json={
                "legs": [
                    {"prediction_id": p[0], "market": "ht_ft", "pick": "1/1"},
                    {"prediction_id": p[1], "market": "ht_total", "pick": "over_0.5"},
                ]
            },
        )
        assert saved.status_code == 201, saved.text
        coupon = saved.json()

    sql.execute(
        "UPDATE football_fixtures SET status='finished', status_detail='FT', home_goals=3, away_goals=1,"
        " ft_home=3, ft_away=1, ht_home=2, ht_away=0 WHERE id=%s",
        (fx[0],),
    )
    sql.execute(
        "UPDATE football_fixtures SET status='finished', status_detail='FT', home_goals=1, away_goals=1,"
        " ft_home=1, ft_away=1 WHERE id=%s",
        (fx[1],),
    )
    clock.advance(hours=6)
    analyst = await make_staff(app, sql, clock, "analist@ornek.com", "ANALYST")
    async with use(analyst.client) as a:
        assert (await a.post("/admin/v1/coupons/settle")).json() == {"legs": 1, "coupons": 0}
        legs_now = dict(sql.execute("SELECT position, result FROM coupon_legs").fetchall())
        assert legs_now == {1: "won", 2: "pending"}  # İY skoru gelmedi: beklemede
    clock.advance(days=4)
    later = await make_staff(
        app, sql, clock, "analist2@ornek.com", "ANALYST"
    )  # oturum süresi doldu
    async with use(later.client) as a:
        assert (await a.post("/admin/v1/coupons/settle")).json() == {"legs": 1, "coupons": 1}
    legs_now = dict(sql.execute("SELECT position, result FROM coupon_legs").fetchall())
    assert legs_now == {1: "won", 2: "void"}  # İY skoru hiç gelmedi: geçersiz
    status = sql.execute("SELECT status FROM coupons WHERE id=%s", (coupon["id"],)).fetchone()[0]
    assert status == "won"


async def test_upcoming_strongest_picks_respect_plan(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any], clock: Clock
) -> None:
    """Yaklaşan maçlar + en olası seçim; anonimde yalnızca 1X2'den türeyen piyasalar."""
    async with new_client(app) as c:
        r = await c.get("/v1/predictions/upcoming?days=2")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["today"] == "2026-11-20" and d["next_match_day"] == "2026-11-20"
        assert d["markets"] == ["1x2", "double_chance"] and d["total"] == 4
        for item in d["items"]:
            # Anonim: skor + maç sonucu bankosu açık; KG, gol çizgileri, yarılar kilitli.
            assert set(item["decision"]) == {
                "play", "verdict", "risk", "candidate", "banko", "result", "score", "best_bet", "extras",
                "btts",
            }  # fmt: skip
            assert "-" in item["decision"]["score"]
            assert item["decision"]["best_bet"] == "ELE" or item["decision"]["best_bet"].startswith(
                "Maç sonucu"
            )
            assert item["pick"]["market"] in ("1x2", "double_chance")
            # En olası seçim, favoriden (1X2) daha düşük olamaz: çifte şans onu kapsar.
            assert item["pick"]["probability"] >= item["favourite"]["probability"] - 1e-9
            assert set(item["one_x_two"]) == {"home", "draw", "away"} and item["home"]
        await member(c, sql, "yakin@ornek.com")
        d = (await c.get("/v1/predictions/upcoming?days=2")).json()
        assert set(d["markets"]) == {"1x2", "double_chance", "total", "btts"}
        assert {i["pick"]["market"] for i in d["items"]} <= set(d["markets"])
        # A–Z karar kartı özeti (yalnızca piyasa hakkıyla): yedi karar, yüzdesiz.
        dec = d["items"][0]["decision"]
        assert set(dec) == {
            "play", "verdict", "candidate", "risk", "banko", "result", "score",
            "first_half_score", "btts", "first_half", "second_half", "total", "best_bet", "extras",
        }  # fmt: skip
        assert dec["verdict"] in ("BANKO", "ADAY", "ELE")
        assert "-" in dec["score"] and "%" not in str(dec)
        assert d["skipped"] == []  # lig takipte değil (is_active yok)
        # Her maç listelenir: tahmini yayımlanmamış maçlar nedeniyle "skipped" içinde.
        comp, season, version, teams = sql.execute(
            "SELECT c.id, s.id, p.model_version_id, array[f.home_team_id, f.away_team_id] FROM football_fixtures f"
            " JOIN football_seasons s ON s.id = f.season_id JOIN football_competitions c ON c.id = s.competition_id"
            " JOIN ml_predictions p ON p.fixture_id = f.id LIMIT 1"
        ).fetchone()
        sql.execute("UPDATE football_competitions SET is_active = true WHERE id = %s", (comp,))
        extra = []
        for k in (10, 11):
            extra.append(sql.execute(
                "INSERT INTO football_fixtures (provider, external_id, season_id, kickoff_at, status,"
                " home_team_id, away_team_id, fetched_at) VALUES ('test', %s, %s, %s, 'scheduled', %s, %s, %s) RETURNING id",
                (str(k), season, NOW + timedelta(hours=k), teams[0], teams[1], NOW),
            ).fetchone()[0])  # fmt: skip
        sql.execute(
            "INSERT INTO ml_predictions (fixture_id, model_version_id, created_at, kickoff_at, status, reliability,"
            " features, feature_hash, data_snapshot, abstain_reasons) VALUES (%s,%s,%s,%s,'abstained','low','{}',%s,'{}',%s)",
            (extra[0], version, NOW - timedelta(hours=1), NOW + timedelta(hours=10), "c" * 64,
             json.dumps([{"code": "stale_data", "message": "Maç verisi güncel değil"}])),
        )  # fmt: skip
        d = (await c.get("/v1/predictions/upcoming?days=2&limit=200")).json()
        skipped = {x["fixture_id"]: x["reason"] for x in d["skipped"]}
        assert skipped[extra[0]] == "Maç verisi güncel değil" and len(skipped) == 2
        assert skipped[extra[1]].startswith("Henüz tahmin yazılmadı")
        assert d["total"] == 4  # yayımlanmış tahminler ayrı; skor/banko uydurulmaz
    # Başlamış maç listelenmez.
    clock.now = NOW + timedelta(hours=3, minutes=30)
    async with new_client(app) as c:
        assert (await c.get("/v1/predictions/upcoming")).json()["total"] == 3
        assert (await c.get("/v1/predictions/upcoming?days=9")).status_code == 422


async def test_target_odds_generate_and_save(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    async with new_client(app) as c:
        await member(c, sql, "hedef@ornek.com")
        r = await c.post(
            "/v1/coupons/generate", json={"date": "2026-11-20", "target_odds": 4, "profile": "low"}
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["profile"] == "target" and d["params"]["target_odds"] == 4
        assert d["target"]["fair_odds"] == pytest.approx(1 / d["joint_probability"], abs=0.006)
        assert 2 <= d["target"]["fair_odds"] <= 8 and "M-G2" in d["target"]["note"]
        body = {
            "profile": "target",
            "params": d["params"],
            "legs": [
                {"prediction_id": x["prediction_id"], "market": x["market"], "pick": x["pick"]}
                for x in d["legs"]
            ],
        }
        saved = await c.post("/v1/coupons", json=body)
        assert saved.status_code == 201, saved.text
        assert saved.json()["profile"] == "target"
        assert (await c.post("/v1/coupons/generate", json={"target_odds": 1.2})).status_code == 422


async def test_entered_nesine_odds_and_manual_transfer(
    app: Any, sql: psycopg.Connection[Any], seeded: dict[str, Any]
) -> None:
    """Nesine'ye otomatik bağlanılmaz: kullanıcı oranları elle girer; toplam oran ve model
    karşılaştırması hesaplanır, kayıtta saklanır; aktarım "otomatik değil" olarak bildirilir."""
    p = seeded["preds"]
    async with new_client(app) as c:
        await member(c, sql, "nesine@ornek.com")
        legs = [
            {"prediction_id": p[0], "market": "1x2", "pick": "home", "odds": 1.45},
            {"prediction_id": p[1], "market": "total", "pick": "over_2.5", "odds": 1.9},
        ]
        r = await c.post("/v1/coupons/preview", json={"profile": "manual", "legs": legs})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["transfer"]["automatic"] is False and "robots.txt" in d["transfer"]["reason"]
        m = d["market"]
        assert m["complete"] is True and m["total_odds"] == pytest.approx(1.45 * 1.9, abs=0.01)
        assert m["source"].startswith("Kullanıcı girişi") and m["same_match_warning"] is False
        leg0 = d["legs"][0]
        assert leg0["entered_odds"] == 1.45 and leg0["model_fair_odds"] > 1 and leg0["market_view"]
        # Eksik oran: toplam hesaplanmaz; geçersiz oran reddedilir.
        part = await c.post(
            "/v1/coupons/preview",
            json={"profile": "manual", "legs": [legs[0], {**legs[1], "odds": None}]},
        )
        assert part.json()["market"]["complete"] is False and part.json()["market"]["missing"] == 1
        bad = await c.post(
            "/v1/coupons/preview",
            json={"profile": "manual", "legs": [{**legs[0], "odds": 0.5}]},
        )
        assert bad.status_code == 422
        saved = await c.post("/v1/coupons", json={"profile": "manual", "legs": legs})
        assert saved.status_code == 201, saved.text
        assert saved.json()["entered_odds"] == [1.45, 1.9]
