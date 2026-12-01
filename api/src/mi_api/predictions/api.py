"""Tahmin ve model yönetimi API'si.

Herkese açık (abonelik kısıtları Faz 6'da):
* ``GET /v1/predictions?date=`` — Türkiye gününe göre maç başına en son tahmin
* ``GET /v1/predictions/fixtures/{id}`` — bir maçın en son tahmini (+ sonuç, varsa)
* ``GET /v1/predictions/performance?days=`` — **gerçekleşmiş** tahmin performansı; yalnızca
  sonuçlanmış, yayımlanmış tahminlerden hesaplanır. Veri yoksa metrik uydurulmaz.

Yönetim (Model Lab):
* ``GET /admin/v1/models`` / ``GET /admin/v1/models/{id}`` — ``models.read``
* ``POST /admin/v1/models/{id}/promote`` — ``models.manage`` (hassas: yeniden doğrulama); şampiyonu
  değiştirir. Geri alma = eski sürümü yeniden şampiyon yapmak. Denetim kaydına yazılır.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from mi_api import audit
from mi_api.billing.plans import LOCK_LABELS, Access, access_for, required_plan
from mi_api.context import (
    DbDep,
    MetaDep,
    OptionalUserDep,
    Principal,
    ServicesDep,
    require_permission,
)
from mi_api.errors import ApiError
from mi_api.football.api import TR, tr_day_bounds
from mi_api.football.models import Competition, Fixture, Team
from mi_api.predictions import decision as protocol
from mi_api.predictions.models import (
    LeagueProfile,
    ModelVersion,
    Prediction,
    PredictionOutcome,
    PredictionReview,
    TeamProfile,
    TuningTrial,
)

DISCLAIMER = (
    "Olasılıklar istatistiksel tahmindir; kesin sonuç veya kazanç garantisi değildir. "
    "Bu platform gerçek bahis işlemi yapmaz."
)
RELIABILITY_LABELS = {"high": "Yüksek", "medium": "Orta", "low": "Düşük"}
CLASSES = ("home", "draw", "away")


def _version_brief(v: ModelVersion) -> dict[str, Any]:
    test = (v.metrics or {}).get("test", {}).get("ensemble", {})
    return {
        "id": v.id,
        "scope_key": v.scope_key,
        "status": v.status,
        "created_at": v.created_at.isoformat(),
        "trained_until": v.trained_until.isoformat(),
        "components": v.components,
        "excluded": v.excluded,
        "temperature": v.temperature,
        "n_rows": v.n_rows,
        "test": {k: test.get(k) for k in ("n", "log_loss", "brier", "ece", "accuracy")},
        "first_half": (v.metrics or {}).get("first_half"),
        "score_test": (v.metrics or {}).get("score_test"),
        "promoted_at": v.promoted_at.isoformat() if v.promoted_at else None,
    }


async def latest_traits(db: AsyncSession, team_ids: set[int]) -> dict[int, list[dict[str, Any]]]:
    """Takımların en güncel hafıza anlık görüntüsündeki davranış cümleleri."""
    if not team_ids:
        return {}
    rows = (
        await db.execute(
            select(TeamProfile.team_id, TeamProfile.profile)
            .where(TeamProfile.team_id.in_(team_ids))
            .order_by(TeamProfile.team_id, TeamProfile.computed_at.desc(), TeamProfile.id.desc())
            .ext(distinct_on(TeamProfile.team_id))
        )
    ).all()
    return {tid: list(prof.get("traits") or []) for tid, prof in rows}


def decision_for(
    p: Prediction,
    v: ModelVersion,
    referee: str | None = None,
    traits: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """A–Z protokolü kararları (ham, maçtan önce yazılmış tahmin kaydından)."""
    return protocol.decide(
        similar=(p.data_snapshot or {}).get("similar"),
        traits=traits,
        component_probs=p.components,
        status=p.status,
        probabilities=p.probabilities,
        reliability=p.reliability,
        features=p.features,
        data_quality=p.data_quality,
        model_agreement=p.model_agreement,
        abstain_reasons=p.abstain_reasons,
        components=v.components,
        referee=referee,
        fixture_id=p.fixture_id,
    )


def prediction_view(
    p: Prediction,
    v: ModelVersion,
    outcome: PredictionOutcome | None,
    referee: str | None = None,
    traits: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    decision = decision_for(p, v, referee, traits)
    if outcome is not None:
        ht = (
            (outcome.ht_home, outcome.ht_away)
            if outcome.ht_home is not None and outcome.ht_away is not None
            else None
        )
        decision["results"] = protocol.evaluate(
            decision, (outcome.home_goals, outcome.away_goals), ht
        )
    return {
        "decision": decision,
        "id": p.id,
        "fixture_id": p.fixture_id,
        "created_at": p.created_at.isoformat(),
        "kickoff_at": p.kickoff_at.isoformat(),
        "kickoff_local": p.kickoff_at.astimezone(TR).isoformat(),
        "status": p.status,
        "probabilities": p.probabilities,
        "reliability": {"level": p.reliability, "label": RELIABILITY_LABELS[p.reliability]},
        "data_quality": p.data_quality,
        "model_agreement": p.model_agreement,
        "uncertainty": p.uncertainty,
        "abstain_reasons": p.abstain_reasons,
        "components": p.components,
        "model": {
            "version_id": v.id,
            "status": v.status,
            "trained_until": v.trained_until.isoformat(),
            "components": v.components,
        },
        "outcome": {
            "home_goals": outcome.home_goals,
            "away_goals": outcome.away_goals,
            "result": outcome.outcome,
            "brier": outcome.brier,
            "log_loss": outcome.log_loss,
            "halftime": (
                {"home_goals": outcome.ht_home, "away_goals": outcome.ht_away}
                if outcome.ht_home is not None
                else None
            ),
            "settled_at": outcome.settled_at.isoformat(),
        }
        if outcome
        else None,
        "disclaimer": DISCLAIMER,
    }


def _latest_per_fixture() -> Any:
    return (
        select(Prediction.id)
        .ext(distinct_on(Prediction.fixture_id))
        .order_by(Prediction.fixture_id, Prediction.created_at.desc(), Prediction.id.desc())
    )


async def _views(db: AsyncSession, ids_stmt: Any) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(Prediction, ModelVersion, PredictionOutcome, Fixture)
            .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
            .join(Fixture, Fixture.id == Prediction.fixture_id)
            .outerjoin(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
            .where(Prediction.id.in_(ids_stmt))
            .order_by(Prediction.kickoff_at, Prediction.fixture_id)
        )
    ).all()
    traits = await latest_traits(
        db, {fx.home_team_id for *_, fx in rows} | {fx.away_team_id for *_, fx in rows}
    )
    return [
        prediction_view(
            p,
            v,
            o,
            fx.referee,
            {"home": traits.get(fx.home_team_id, []), "away": traits.get(fx.away_team_id, [])},
        )
        for p, v, o, fx in rows
    ]


def _calibration(rows: list[tuple[list[float], int]], bins: int = 10) -> list[dict[str, Any]]:
    edges = [i / bins for i in range(bins + 1)]
    out = []
    for i in range(bins):
        sel = [
            (max(p), int(p.index(max(p)) == y))
            for p, y in rows
            if (edges[i] < max(p) <= edges[i + 1]) or (i == 0 and max(p) <= edges[1])
        ]
        if sel:
            out.append(
                {
                    "bin_low": edges[i],
                    "bin_high": edges[i + 1],
                    "mean_confidence": sum(c for c, _ in sel) / len(sel),
                    "observed_rate": sum(h for _, h in sel) / len(sel),
                    "count": len(sel),
                }
            )
    return out


def redact(view: dict[str, Any], access: Access) -> dict[str, Any]:
    """Plan haklarına göre tahmin görünümünü daraltır (kontrol sunucuda yapılır)."""
    locked: list[dict[str, str]] = []
    probs = view.get("probabilities")
    if probs is not None:
        probs = {k: v for k, v in probs.items() if k != "score_matrix"}
        if not access.allows("predictions.markets"):
            probs = {"1x2": probs["1x2"]}
            locked.append(
                {
                    "key": "predictions.markets",
                    "label": LOCK_LABELS["predictions.markets"],
                    "required_plan": required_plan("predictions.markets"),
                }
            )
        view["probabilities"] = probs
    if not access.allows("predictions.markets"):
        # Kararlar skor dağılımından (tüm piyasalardan) çıkar: aynı hak.
        view["decision"] = {
            "locked": True,
            "label": "Karar kartı (banko, skor, KG, yarılar, toplam gol)",
            "required_plan": required_plan("predictions.markets"),
        }
    if not access.allows("predictions.uncertainty"):
        if view.get("uncertainty"):
            locked.append(
                {
                    "key": "predictions.uncertainty",
                    "label": LOCK_LABELS["predictions.uncertainty"],
                    "required_plan": required_plan("predictions.uncertainty"),
                }
            )
        view["uncertainty"] = {}
    if not access.allows("predictions.components"):
        if view.get("components"):
            locked.append(
                {
                    "key": "predictions.components",
                    "label": LOCK_LABELS["predictions.components"],
                    "required_plan": required_plan("predictions.components"),
                }
            )
        view["components"] = {}
        view["model"] = {**view["model"], "components": {}}
    view["access"] = {"plan": access.plan, "locked": locked}
    return view


DECISION_KEYS = (
    "banko", "candidate", "result", "score", "score_top3", "first_half_score", "btts",
    "first_half", "second_half", "total", "best_bet",
)  # fmt: skip
PERIODS = {"day": 1, "week": 7, "month": 30}


def _stats(reviews: list[PredictionReview]) -> dict[str, dict[str, int]]:
    stats = {k: {"made": 0, "hit": 0} for k in DECISION_KEYS}
    for r in reviews:
        for k, ok in (r.results or {}).items():
            if k in stats and ok is not None:
                stats[k]["made"] += 1
                stats[k]["hit"] += int(bool(ok))
    return stats


async def _decision_record(db: AsyncSession, since: Any) -> dict[str, Any]:
    """Karar kartının karnesi: maç başına bir inceleme (maçtan önceki son tahmin kaydı).

    İncelemeler maç sonrası bir kez yazılır ve değiştirilemez (``ml_prediction_reviews``);
    ELE denen satırlar sayılmaz. Sayılar gerçektir, örnek veri yoktur."""
    reviews = list(
        (
            await db.execute(select(PredictionReview).where(PredictionReview.reviewed_at >= since))
        ).scalars()
    )
    return {
        "version": protocol.VERSION,
        "settled": len(reviews),
        "played": sum(r.verdict == "BANKO" for r in reviews),
        "candidates": sum(r.verdict == "ADAY" for r in reviews),
        "stats": _stats(reviews),
    }


async def _model_tests(db: AsyncSession) -> list[dict[str, Any]]:
    """Şampiyon modellerin görülmemiş test dönemindeki gerçek isabeti (eğitimde ölçülür)."""
    rows = (
        await db.execute(select(ModelVersion).where(ModelVersion.status == "champion"))
    ).scalars()
    comp_names = dict((await db.execute(select(Competition.id, Competition.name))).all())
    out = []
    for v in rows:
        m = v.metrics or {}
        ens = m.get("test", {}).get("ensemble", {})
        st = m.get("score_test") or {}
        ids = (v.scope or {}).get("competition_ids") or []
        out.append(
            {
                "scope": ", ".join(comp_names.get(i, str(i)) for i in ids) or v.scope_key,
                "period": (m.get("periods") or {}).get("test"),
                "n": ens.get("n"),
                "accuracy_1x2": ens.get("accuracy"),
                "brier": ens.get("brier"),
                "log_loss": ens.get("log_loss"),
                "score_n": st.get("n"),
                "top1_hits": st.get("top1_hits"),
                "top3_hits": st.get("top3_hits"),
                "btts_hits": st.get("btts_hits"),
                "over_under_25_hits": st.get("over_under_25_hits"),
            }
        )
    return sorted(out, key=lambda r: r["scope"])


async def learning_report(db: AsyncSession, now: Any, period: str) -> dict[str, Any]:
    """Günlük / haftalık / aylık öğrenme raporu (yalnızca sonuçlanmış gerçek maçlar)."""
    since = now - timedelta(days=PERIODS[period])
    rows = (
        await db.execute(
            select(PredictionReview, Fixture, Competition.name, PredictionOutcome)
            .join(Fixture, Fixture.id == PredictionReview.fixture_id)
            .join(Competition, Competition.id == PredictionReview.competition_id)
            .join(
                PredictionOutcome,
                PredictionOutcome.prediction_id == PredictionReview.prediction_id,
            )
            .where(PredictionReview.reviewed_at >= since)
        )
    ).all()
    reviews = [r for r, *_ in rows]
    by_league: dict[str, list[PredictionReview]] = {}
    by_team: dict[int, list[PredictionReview]] = {}
    by_ht: dict[str, list[PredictionReview]] = {}
    errors: dict[str, int] = {}
    briers, lls = [], []
    for r, fx, comp, o in rows:
        by_league.setdefault(comp, []).append(r)
        for t in (fx.home_team_id, fx.away_team_id):
            by_team.setdefault(t, []).append(r)
        ht = (r.actual or {}).get("ht")
        state = (
            "veri yok"
            if not ht
            else "İY ev sahibi önde"
            if ht[0] > ht[1]
            else "İY berabere"
            if ht[0] == ht[1]
            else "İY deplasman önde"
        )
        by_ht.setdefault(state, []).append(r)
        for e in r.errors or []:
            errors[e["category"]] = errors.get(e["category"], 0) + 1
        if o.brier is not None and o.log_loss is not None:
            briers.append(o.brier)
            lls.append(o.log_loss)
    names = (
        dict((await db.execute(select(Team.id, Team.name).where(Team.id.in_(by_team)))).all())
        if by_team
        else {}
    )

    def picks(rs: list[PredictionReview]) -> dict[str, int]:
        st = _stats(rs)
        return {
            "matches": len(rs),
            "banko_made": st["banko"]["made"],
            "banko_hit": st["banko"]["hit"],
            "candidate_made": st["candidate"]["made"],
            "candidate_hit": st["candidate"]["hit"],
            "score_hit": st["score"]["hit"],
            "total_made": st["total"]["made"],
            "total_hit": st["total"]["hit"],
        }

    teams: list[dict[str, Any]] = [
        {"team_id": t, "name": names.get(t, str(t)), **picks(rs)}
        for t, rs in by_team.items()
        if len(rs) >= 3
    ]
    graded = [t for t in teams if t["banko_made"] + t["total_made"] >= 3]

    def rate(t: dict[str, Any]) -> float:
        made = t["banko_made"] + t["total_made"]
        return (t["banko_hit"] + t["total_hit"]) / made if made else 0.0

    graded.sort(key=rate, reverse=True)
    return {
        "period": period,
        "since": since.isoformat(),
        "matches": len(reviews),
        "verdicts": {v: sum(r.verdict == v for r in reviews) for v in ("BANKO", "ADAY", "ELE")},
        "stats": _stats(reviews),
        "leagues": [{"name": k, **picks(v)} for k, v in sorted(by_league.items())],
        "scenarios": [{"name": k, **picks(v)} for k, v in sorted(by_ht.items())],
        "errors": sorted(
            ({"category": k, "count": v} for k, v in errors.items()), key=lambda e: -e["count"]
        ),
        "teams_best": graded[:5],
        "teams_worst": list(reversed(graded[-5:])) if len(graded) > 5 else [],
        "model": {
            "brier": sum(briers) / len(briers) if briers else None,
            "log_loss": sum(lls) / len(lls) if lls else None,
            "uniform_log_loss": math.log(3),
        },
        "roi": None,
        "clv": None,
        "odds_note": "ROI ve CLV için lisanslı oran verisi gerekir (M-G2); bağlı değil, "
        "uydurma değer gösterilmez.",
    }


async def team_profile_view(db: AsyncSession, team_id: int) -> dict[str, Any]:
    team = await db.get(Team, team_id)
    if team is None:
        raise ApiError(404, "not_found", "Takım bulunamadı")
    row = (
        await db.execute(
            select(TeamProfile)
            .where(TeamProfile.team_id == team_id)
            .order_by(TeamProfile.computed_at.desc(), TeamProfile.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    snapshots = (
        await db.execute(
            select(func.count()).select_from(TeamProfile).where(TeamProfile.team_id == team_id)
        )
    ).scalar_one()
    league = None
    if row is not None and row.profile.get("league_id"):
        league = (
            await db.execute(
                select(LeagueProfile.profile)
                .where(LeagueProfile.competition_id == row.profile["league_id"])
                .order_by(LeagueProfile.computed_at.desc(), LeagueProfile.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    return {
        "team": {"id": team.id, "name": team.name, "logo_url": team.logo_url},
        "data_status": "ok" if row is not None else "no_profile",
        "computed_at": row.computed_at.isoformat() if row else None,
        "as_of": row.as_of.isoformat() if row else None,
        "snapshots": snapshots,
        "profile": row.profile if row else None,
        "league": league,
    }


def create_predictions_router() -> APIRouter:
    router = APIRouter(tags=["predictions"])

    @router.get("/v1/predictions")
    async def list_predictions(
        db: DbDep,
        services: ServicesDep,
        user: OptionalUserDep,
        day: Annotated[date | None, Query(alias="date")] = None,
    ) -> dict[str, Any]:
        local_day = day or services.clock().astimezone(TR).date()
        start, end = tr_day_bounds(local_day)
        ids = _latest_per_fixture().where(
            Prediction.kickoff_at >= start, Prediction.kickoff_at < end
        )
        access = await access_for(db, user.user.id if user else None, services.clock())
        items = [redact(v, access) for v in await _views(db, ids.subquery().select())]
        return {"date": local_day.isoformat(), "items": items, "disclaimer": DISCLAIMER}

    @router.get("/v1/predictions/report")
    async def report(
        db: DbDep,
        services: ServicesDep,
        period: Annotated[str, Query(pattern="^(day|week|month)$")] = "week",
    ) -> dict[str, Any]:
        return await learning_report(db, services.clock(), period)

    @router.get("/v1/football/teams/{team_id}/profile")
    async def team_profile(team_id: int, db: DbDep) -> dict[str, Any]:
        return await team_profile_view(db, team_id)

    @router.get("/v1/predictions/fixtures/{fixture_id}")
    async def fixture_prediction(
        fixture_id: int, db: DbDep, services: ServicesDep, user: OptionalUserDep
    ) -> dict[str, Any]:
        ids = _latest_per_fixture().where(Prediction.fixture_id == fixture_id)
        items = await _views(db, ids.subquery().select())
        if not items:
            raise ApiError(404, "no_prediction", "Bu maç için tahmin yok")
        access = await access_for(db, user.user.id if user else None, services.clock())
        return redact(items[0], access)

    @router.get("/v1/predictions/performance")
    async def performance(
        db: DbDep, services: ServicesDep, days: Annotated[int, Query(ge=1, le=3650)] = 365
    ) -> dict[str, Any]:
        since = services.clock() - timedelta(days=days)
        rows = (
            await db.execute(
                select(Prediction.status, Prediction.probabilities, PredictionOutcome)
                .join(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
                .where(PredictionOutcome.settled_at >= since)
            )
        ).all()
        published = [(p, o) for s, p, o in rows if s == "published" and p]
        abstained = sum(1 for s, _, _ in rows if s == "abstained")
        decisions = await _decision_record(db, since)
        model_tests = await _model_tests(db)
        if not published:
            return {
                "decisions": decisions,
                "model_tests": model_tests,
                "data_status": "no_settled_predictions",
                "detail": "Henüz sonuçlanmış tahmin yok; performans metriği gösterilmez.",
                "settled_published": 0,
                "settled_abstained": abstained,
                "window_days": days,
            }
        pairs = [
            ([float(p["1x2"][k]) for k in CLASSES], CLASSES.index(o.outcome)) for p, o in published
        ]
        n = len(pairs)
        ht = [o for _, o in published if o.ht_log_loss is not None]
        first_half = (
            {
                "settled": len(ht),
                "brier": sum(o.ht_brier or 0.0 for o in ht) / len(ht),
                "log_loss": sum(o.ht_log_loss or 0.0 for o in ht) / len(ht),
            }
            if ht
            else None
        )
        return {
            "data_status": "ok",
            "decisions": decisions,
            "model_tests": model_tests,
            "first_half": first_half,
            "window_days": days,
            "settled_published": n,
            "settled_abstained": abstained,
            "brier": sum(o.brier or 0.0 for _, o in published) / n,
            "log_loss": sum(o.log_loss or 0.0 for _, o in published) / n,
            "accuracy": sum(1 for p, y in pairs if p.index(max(p)) == y) / n,
            "uniform_log_loss": math.log(3),
            "reliability": _calibration(pairs),
            "note": (
                "Yalnızca maç başlamadan önce yayımlanmış ve sonuçlanmış tahminler; "
                "geçmiş tahminler değiştirilemez."
            ),
        }

    # --- Model Lab ------------------------------------------------------------------------------

    @router.get("/admin/v1/models")
    async def list_models(
        db: DbDep,
        _: Principal = Depends(require_permission("models.read")),
        scope_key: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        stmt = select(ModelVersion).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc())
        if scope_key:
            stmt = stmt.where(ModelVersion.scope_key == scope_key)
        versions = (await db.execute(stmt.limit(200))).scalars().all()
        champions = {v.scope_key: v for v in versions if v.status == "champion"}
        items = []
        for v in versions:
            brief = _version_brief(v)
            champ = champions.get(v.scope_key)
            if v.status == "challenger" and champ is not None:
                a, b = brief["test"].get("log_loss"), _version_brief(champ)["test"].get("log_loss")
                brief["vs_champion"] = {
                    "champion_id": champ.id,
                    "log_loss_delta": (a - b) if a is not None and b is not None else None,
                    "note": "Test dönemleri farklı olabilir (eğitim kesim tarihlerine bakın)",
                }
            items.append(brief)
        return {"items": items}

    @router.get("/admin/v1/models/{version_id}")
    async def get_model(
        version_id: int, db: DbDep, _: Principal = Depends(require_permission("models.read"))
    ) -> dict[str, Any]:
        v = await db.get(ModelVersion, version_id)
        if v is None:
            raise ApiError(404, "not_found", "Model sürümü bulunamadı")
        trials = (
            (
                await db.execute(
                    select(TuningTrial)
                    .where(TuningTrial.model_version_id == v.id)
                    .order_by(TuningTrial.number)
                )
            )
            .scalars()
            .all()
        )
        predictions = (
            await db.execute(select(func.count()).where(Prediction.model_version_id == v.id))
        ).scalar_one()
        return {
            **_version_brief(v),
            "config": v.config,
            "metrics": v.metrics,
            "feature_importance": v.feature_importance,
            "data_fingerprint": v.data_fingerprint,
            "seed": v.seed,
            "predictions": predictions,
            "trials": [
                {"number": t.number, "state": t.state, "value": t.value, "params": t.params}
                for t in trials
            ],
        }

    @router.post("/admin/v1/models/{version_id}/promote")
    async def promote(
        version_id: int,
        db: DbDep,
        services: ServicesDep,
        meta: MetaDep,
        admin: Principal = Depends(require_permission("models.manage")),
    ) -> dict[str, Any]:
        v = await db.get(ModelVersion, version_id, with_for_update=True)
        if v is None:
            raise ApiError(404, "not_found", "Model sürümü bulunamadı")
        if v.status == "champion":
            raise ApiError(409, "already_champion", "Bu sürüm zaten şampiyon")
        if not (v.metrics or {}).get("test", {}).get("ensemble", {}).get("n"):
            raise ApiError(409, "not_evaluated", "Test metriği olmayan sürüm şampiyon yapılamaz")
        previous = (
            await db.execute(
                select(ModelVersion.id).where(
                    ModelVersion.scope_key == v.scope_key, ModelVersion.status == "champion"
                )
            )
        ).scalar_one_or_none()
        await db.execute(
            update(ModelVersion)
            .where(ModelVersion.scope_key == v.scope_key, ModelVersion.status == "champion")
            .values(status="retired")
        )
        await db.flush()
        v.status = "champion"
        v.promoted_at = services.clock()
        v.promoted_by = admin.user.id
        await audit.record(
            db, "admin.model_promoted", actor_type="admin", actor_id=admin.actor_id,
            target_type="model_version", target_id=str(v.id), ip=meta.ip,
            details={"scope_key": v.scope_key, "previous_champion": previous},
        )  # fmt: skip
        return _version_brief(v)

    return router
