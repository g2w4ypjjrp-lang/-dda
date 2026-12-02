"""Kupon API'si ve sonuçlandırma.

Kullanıcı (oturum gerekli; abonelik kısıtı Faz 6'da):
* ``POST /v1/coupons/generate`` — otomatik kupon taslağı (kaydetmez)
* ``POST /v1/coupons`` — kuponu kaydeder. Olasılıklar **sunucuda** tahmin kayıtlarından yeniden
  hesaplanır; istemcinin gönderdiği olasılığa güvenilmez. Kayıt değiştirilemez.
* ``GET /v1/coupons`` / ``GET /v1/coupons/{id}`` — kendi kupon geçmişi

Yönetim:
* ``GET /admin/v1/coupons`` — ``coupons.read``: tüm kuponlar ve gerçekleşen/beklenen özet
* ``POST /admin/v1/coupons/settle`` — ``coupons.manage``: sonuçlandırmayı hemen çalıştırır

Sonuçlandırma: maç bittiğinde seçim 90' skoruna göre tutar/tutmaz; iptal veya yarıda kalan maç
"geçersiz" (void) olur. Bir seçim tutmazsa kupon kaybeder; geri kalanların hepsi tutar veya geçersiz
olursa kupon kazanır (hepsi geçersizse kupon geçersiz).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mi_api import audit
from mi_api.billing.plans import access_for, consume, plan_required
from mi_api.context import (
    DbDep,
    MetaDep,
    OptionalUserDep,
    Principal,
    ServicesDep,
    UserDep,
    enforce_limit,
    require_permission,
)
from mi_api.coupons.engine import (
    MARKET_CODES,
    Candidate,
    CouponError,
    Leg,
    build,
    build_target,
    evaluate,
    fixture_joint,
    market,
    risk_text,
    strongest_pick,
)
from mi_api.coupons.models import Coupon, CouponLeg
from mi_api.engage.notify import notify
from mi_api.errors import ApiError
from mi_api.football.api import TR
from mi_api.football.models import Competition, Fixture, Season, Team
from mi_api.ops import flags
from mi_api.predictions.models import ModelVersion, Prediction
from mi_api.virtual.service import settle_tickets

DISCLAIMER = (
    "Kupon olasılıkları model tahminidir; kesin sonuç veya kazanç garantisi değildir. "
    "Platform gerçek bahis işlemi yapmaz."
)
ODDS_NOTE = "Lisanslı oran verisi bağlı değil: toplam oran ve beklenen değer (EV) hesaplanmaz."
REL_ORDER = {"low": 0, "medium": 1, "high": 2}
KICKOFF_MARGIN = timedelta(minutes=5)

Home = aliased(Team)
Away = aliased(Team)


class GenerateBody(BaseModel):
    day: date | None = Field(default=None, alias="date")
    days: int = Field(default=1, ge=1, le=7)  # başlangıç gününden itibaren kaç gün taranır
    profile: Literal["low", "balanced", "high"] = "balanced"
    size: int = Field(default=3, ge=1, le=10)
    # Hedef oran modu: model adil oranı bu değere yakın kupon (ör. 20 → 50 ₺ ile 1.000 ₺).
    target_odds: float | None = Field(default=None, ge=1.5, le=1000)
    competition_ids: list[int] | None = Field(default=None, max_length=50)
    markets: list[str] | None = Field(default=None, max_length=10)


class LegIn(BaseModel):
    prediction_id: int = Field(ge=1)
    market: str = Field(max_length=16)
    pick: str = Field(max_length=16)
    # Kullanıcının Nesine'de gördüğü oran (elle girilir; sistem Nesine'den veri çekmez).
    odds: float | None = Field(default=None, ge=1.01, le=1000)


class SaveBody(BaseModel):
    profile: Literal["low", "balanced", "high", "manual", "target"] = "manual"
    legs: list[LegIn] = Field(min_length=1, max_length=20)
    params: dict[str, Any] = Field(default_factory=dict)


TRANSFER = {
    "automatic": False,
    "reason": (
        "Nesine'nin herkese açık bir kupon aktarma, kupon kaydetme veya hesap bağlama "
        "arayüzü yok; oran ve hesap sunucuları otomatik erişime kapalı (robots.txt). "
        "Bu yüzden kupon Nesine'ye otomatik aktarılmaz ve hesabınıza bağlanılmaz."
    ),
    "manual_steps": [
        "Nesine'de kendi hesabınızla oturum açın (şifreniz bu sitede hiç istenmez).",
        "Aşağıdaki listedeki maçları ve bahis türlerini Nesine'de bulun.",
        "Nesine'deki oranları bu sayfadaki oran alanlarına girip değerlendirmeyi güncelleyin.",
        "Oynayıp oynamamaya, ne kadar oynayacağınıza siz karar verirsiniz; bu site bahis yapmaz.",
    ],
}


def apply_entered_odds(draft: dict[str, Any], legs: list[LegIn]) -> dict[str, Any]:
    """Kullanıcının Nesine'den elle girdiği oranlarla kupon değerlendirmesi.

    Oranlar doğrulanmaz (sistem Nesine'ye bağlanmaz); kaynağı "kullanıcı girişi" olarak yazılır.
    Oranın ima ettiği olasılık = 1/oran (bahis marjı dahil, bu yüzden toplamları %100'ü aşar).
    Model adil oranıyla karşılaştırma bilgi amaçlıdır; kazanç garantisi değildir."""
    draft["transfer"] = TRANSFER
    entered = [leg.odds for leg in legs]
    if not any(entered):
        draft["market"] = None
        return draft
    fixtures = [leg["fixture_id"] for leg in draft["legs"]]
    for leg, o in zip(draft["legs"], entered, strict=True):
        p = float(leg["probability"])
        leg["model_fair_odds"] = round(1 / p, 2) if p > 0 else None
        leg["entered_odds"] = o
        if o:
            leg["market_view"] = (
                "Girilen oran, modelin adil oranından yüksek: model bu seçimi piyasadan daha "
                "olası görüyor."
                if o > 1 / p * 1.03
                else "Girilen oran, modelin adil oranından düşük: piyasa bu seçimi modelden "
                "daha olası görüyor; model avantajı yok."
                if o < 1 / p * 0.97
                else "Girilen oran modelin adil oranına yakın."
            )
    complete = all(entered)
    total = 1.0
    for o in entered:
        total *= o or 1.0
    jp = float(draft["joint_probability"])
    draft["market"] = {
        "source": "Kullanıcı girişi (Nesine'den elle)",
        "complete": complete,
        "missing": sum(o is None for o in entered),
        "total_odds": round(total, 2) if complete else None,
        "model_fair_odds": round(1 / jp, 2) if jp > 0 else None,
        "same_match_warning": len(set(fixtures)) < len(fixtures),
        "note": (
            "Toplam oran seçim oranlarının çarpımıdır. Oranlar sizin girdiğiniz değerlerdir; "
            "maç başlamadan değişebilir. Aynı maçtan birden fazla seçim Nesine'de kombine "
            "edilemeyebilir."
        ),
    }
    return draft


def _bounds(day: date, days: int = 1) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=TR)
    return start.astimezone(UTC), (start + timedelta(days=days)).astimezone(UTC)


def _info(fx: Fixture, home: Team, away: Team, comp: Competition) -> dict[str, Any]:
    return {
        "fixture_id": fx.id,
        "kickoff_at": fx.kickoff_at.isoformat(),
        "kickoff_local": fx.kickoff_at.astimezone(TR).isoformat(),
        "home": home.name,
        "away": away.name,
        "home_logo": home.logo_url,
        "away_logo": away.logo_url,
        "competition": {"id": comp.id, "name": comp.name, "logo_url": comp.logo_url},
    }


def _candidate_query() -> Any:
    latest = (
        select(Prediction.id)
        .ext(distinct_on(Prediction.fixture_id))
        .order_by(Prediction.fixture_id, Prediction.created_at.desc(), Prediction.id.desc())
    )
    return (
        select(Prediction, Fixture, Home, Away, Competition)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .join(Home, Home.id == Fixture.home_team_id)
        .join(Away, Away.id == Fixture.away_team_id)
        .join(Season, Season.id == Fixture.season_id)
        .join(Competition, Competition.id == Season.competition_id)
        .where(Prediction.id.in_(latest.subquery().select()))
    )


async def _candidates(
    db: AsyncSession,
    *,
    start: datetime,
    end: datetime,
    now: datetime,
    competition_ids: list[int] | None,
) -> list[Candidate]:
    stmt = _candidate_query().where(
        Prediction.status == "published",
        Fixture.status.in_(("scheduled", "tbd")),
        Fixture.kickoff_at >= max(start, now + KICKOFF_MARGIN),
        Fixture.kickoff_at < end,
    )
    if competition_ids:
        stmt = stmt.where(Competition.id.in_(competition_ids))
    rows = (await db.execute(stmt.order_by(Fixture.kickoff_at))).all()
    return [
        Candidate(
            prediction_id=p.id,
            fixture_id=fx.id,
            probabilities=p.probabilities or {},
            reliability=p.reliability,
            info={
                **_info(fx, h, a, c),
                "model_version_id": p.model_version_id,
                "prediction_created_at": p.created_at.isoformat(),
            },
        )
        for p, fx, h, a, c in rows
    ]


async def _skipped(
    db: AsyncSession, *, start: datetime, end: datetime, now: datetime, limit: int
) -> list[dict[str, Any]]:
    """Takip edilen liglerde, pencerede başlamamış ama tahmini yayımlanmamış maçlar ve nedeni."""
    rows = (
        await db.execute(
            select(Fixture, Home, Away, Competition)
            .join(Home, Home.id == Fixture.home_team_id)
            .join(Away, Away.id == Fixture.away_team_id)
            .join(Season, Season.id == Fixture.season_id)
            .join(Competition, Competition.id == Season.competition_id)
            .where(
                Competition.is_active.is_(True),
                Fixture.status.in_(("scheduled", "tbd")),
                Fixture.kickoff_at >= max(start, now + KICKOFF_MARGIN),
                Fixture.kickoff_at < end,
            )
            .order_by(Fixture.kickoff_at)
        )
    ).all()
    if not rows:
        return []
    latest = {
        p.fixture_id: p
        for p in (
            await db.scalars(
                select(Prediction)
                .ext(distinct_on(Prediction.fixture_id))
                .where(Prediction.fixture_id.in_([fx.id for fx, *_ in rows]))
                .order_by(Prediction.fixture_id, Prediction.created_at.desc(), Prediction.id.desc())
            )
        ).all()
    }
    out: list[dict[str, Any]] = []
    for fx, h, a, c in rows:
        p = latest.get(fx.id)
        if p is not None and p.status == "published":
            continue
        reasons = (
            [str(r.get("message")) for r in (p.abstain_reasons or []) if r.get("message")]
            if p
            else []
        )
        reason = (
            reasons[0]
            if reasons
            else "Model bu maç için tahmin yayımlamadı."
            if p
            else "Henüz tahmin yazılmadı (bu ligde eğitilmiş model yok ya da veri bekleniyor)."
        )
        out.append({**_info(fx, h, a, c), "reason": reason})
    return out[:limit]


def _draft(legs: list[tuple[Candidate, str, str, float]], profile: str) -> dict[str, Any]:
    engine_legs = [
        Leg(c.fixture_id, market(code, pick), c.probabilities) for c, code, pick, _ in legs
    ]
    ev = evaluate(engine_legs)
    weakest = min((c.reliability for c, *_ in legs), key=lambda r: REL_ORDER.get(r, 0))
    return {
        "profile": profile,
        "legs": [
            {
                "prediction_id": c.prediction_id,
                "market": code,
                "pick": pick,
                "label": market(code, pick).label,
                "probability": p,
                "reliability": c.reliability,
                **c.info,
            }
            for c, code, pick, p in legs
        ],
        **ev.as_dict(),
        "risk": risk_text(ev.joint_probability, len(legs), weakest),
        "odds": None,
        "odds_note": ODDS_NOTE,
        "disclaimer": DISCLAIMER,
    }


async def settle_coupons(db: AsyncSession, now: datetime) -> dict[str, int]:
    rows = (
        await db.execute(
            select(CouponLeg, Fixture)
            .join(Fixture, Fixture.id == CouponLeg.fixture_id)
            .where(
                CouponLeg.result == "pending",
                Fixture.status.in_(("finished", "cancelled", "abandoned")),
            )
            .with_for_update(of=CouponLeg)
        )
    ).all()
    legs_settled = 0
    touched: set[int] = set()
    for leg, fx in rows:
        if fx.status in ("cancelled", "abandoned"):
            leg.result = "void"
        else:
            if fx.ft_home is not None and fx.ft_away is not None:
                h, a = fx.ft_home, fx.ft_away
            elif (
                fx.status_detail in ("FT", "FINISHED")
                and fx.home_goals is not None
                and fx.away_goals is not None
            ):
                h, a = fx.home_goals, fx.away_goals
            else:
                continue  # 90' skoru bilinmiyor; beklemede kalır
            m = market(leg.market, leg.pick)
            if m.half:
                x, y = fx.ht_home, fx.ht_away
                if x is None or y is None or x > h or y > a:
                    # İY skoru bilinmiyor/tutarsız: seçim beklemede kalır; maç 3 günden eskiyse
                    # sağlayıcının veriyi düzeltmesi beklenmez, seçim geçersiz sayılır.
                    if fx.kickoff_at > now - timedelta(days=3):
                        continue
                    leg.result = "void"
                    legs_settled += 1
                    touched.add(leg.coupon_id)
                    continue
            else:
                x = y = -1
            leg.result = "won" if m.predicate(h, a, x, y) else "lost"
        legs_settled += 1
        touched.add(leg.coupon_id)
    await db.flush()
    coupons_settled = 0
    for coupon_id in touched:
        coupon = await db.get(Coupon, coupon_id, with_for_update=True)
        if coupon is None or coupon.status != "pending":
            continue
        results = (
            (await db.execute(select(CouponLeg.result).where(CouponLeg.coupon_id == coupon_id)))
            .scalars()
            .all()
        )
        if "lost" in results:
            coupon.status = "lost"
        elif "pending" in results:
            continue
        elif all(r == "void" for r in results):
            coupon.status = "void"
        else:
            coupon.status = "won"
        coupon.settled_at = now
        if coupon.user_id is not None:
            label = {"won": "tuttu", "lost": "tutmadı", "void": "geçersiz sayıldı"}[coupon.status]
            await notify(
                db,
                coupon.user_id,
                "coupon",
                f"Kuponunuz {label}",
                f"#{coupon.id} numaralı {coupon.legs_count} seçimlik kupon sonuçlandı.",
                now=now,
                link="/kuponlar",
                dedupe_key=f"coupon:{coupon.id}",
            )
        coupons_settled += 1
        await db.flush()
        # Bu kupona bağlı sanal biletler (Faz 5) aynı işlemde sonuçlanır.
        await settle_tickets(db, coupon, "void" in results, now)
    return {"legs": legs_settled, "coupons": coupons_settled}


async def coupon_view(db: AsyncSession, coupon: Coupon) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(CouponLeg, Fixture, Home, Away)
            .join(Fixture, Fixture.id == CouponLeg.fixture_id)
            .join(Home, Home.id == Fixture.home_team_id)
            .join(Away, Away.id == Fixture.away_team_id)
            .where(CouponLeg.coupon_id == coupon.id)
            .order_by(CouponLeg.position)
        )
    ).all()
    return {
        "id": coupon.id,
        "created_at": coupon.created_at.isoformat(),
        "profile": coupon.profile,
        "status": coupon.status,
        "settled_at": coupon.settled_at.isoformat() if coupon.settled_at else None,
        "joint_probability": coupon.joint_probability,
        "evaluation": coupon.evaluation,
        "entered_odds": (coupon.params or {}).get("entered_odds"),
        "legs": [
            {
                "position": leg.position,
                "fixture_id": leg.fixture_id,
                "home": h.name,
                "away": a.name,
                "kickoff_at": leg.kickoff_at.isoformat(),
                "label": leg.label,
                "market": leg.market,
                "pick": leg.pick,
                "probability": leg.probability,
                "reliability": leg.reliability,
                "result": leg.result,
                "score": {"home": fx.ft_home, "away": fx.ft_away}
                if fx.ft_home is not None
                else None,
            }
            for leg, fx, h, a in rows
        ],
        "odds_note": ODDS_NOTE,
        "disclaimer": DISCLAIMER,
    }


async def _resolve(
    db: AsyncSession, body: SaveBody, now: datetime
) -> tuple[dict[str, Any], list[tuple[Candidate, str, str, float]]]:
    """Seçimleri sunucuda tahmin kayıtlarından çözer ve kuponu değerlendirir (kaydetmez)."""
    ids = sorted({leg.prediction_id for leg in body.legs})
    rows = (await db.execute(_candidate_query().where(Prediction.id.in_(ids)))).all()
    by_id = {p.id: (p, fx, h, a, c) for p, fx, h, a, c in rows}
    legs: list[tuple[Candidate, str, str, float]] = []
    seen: set[tuple[int, str, str]] = set()
    for leg_in in body.legs:
        row = by_id.get(leg_in.prediction_id)
        if row is None:
            raise ApiError(
                422,
                "stale_prediction",
                "Tahmin bulunamadı veya maçın daha yeni bir tahmini var; kuponu yeniden oluşturun",
            )
        p, fx, h, a, c = row
        if p.status != "published" or not p.probabilities:
            raise ApiError(422, "abstained", "Model bu maç için tahmin yayımlamadı")
        if fx.status not in ("scheduled", "tbd") or fx.kickoff_at <= now + KICKOFF_MARGIN:
            raise ApiError(
                422, "kickoff_passed", f"{h.name} – {a.name} başlamış veya başlamak üzere"
            )
        if (p.id, leg_in.market, leg_in.pick) in seen:
            raise ApiError(422, "duplicate_leg", "Aynı seçim iki kez eklenemez")
        seen.add((p.id, leg_in.market, leg_in.pick))
        try:
            m = market(leg_in.market, leg_in.pick)
            prob = fixture_joint([Leg(fx.id, m, p.probabilities)])
        except CouponError as exc:
            raise ApiError(422, exc.code, str(exc)) from exc
        cand = Candidate(p.id, fx.id, p.probabilities, p.reliability, _info(fx, h, a, c))
        legs.append((cand, m.code, m.pick, prob))
    try:
        draft = _draft(legs, body.profile)
    except CouponError as exc:
        raise ApiError(422, exc.code, str(exc)) from exc
    return draft, legs


def _check_plan(access: Any, body: SaveBody) -> None:
    if not access.allows("coupons.enabled"):
        raise plan_required("coupons.enabled")
    if len({leg.prediction_id for leg in body.legs}) > int(access.get("coupons.max_legs", 0)):
        raise ApiError(
            403,
            "plan_limit",
            f"Paketinizde kupon en fazla {access.get('coupons.max_legs')} maç olabilir",
        )


# 1X2'den türetilen piyasalar herkese açık (aynı bilgiyi taşır); diğerleri paket hakkıyla.
BASIC_CODES = frozenset({"1x2", "double_chance"})
MARKET_PLAN_CODES = BASIC_CODES | {"total", "btts"}
FAVOURITE = {"home": "1", "draw": "X", "away": "2"}
# Paketsiz kullanıcıya da açık karar özeti: skor, maç sonucu, banko/aday (yalnız MS), KG kararı
# (kullanıcı: "KG maç listesi"), yarı seçimleri, karar.
FREE_DECISION_KEYS = (
    "play", "verdict", "risk", "candidate", "banko", "result", "score", "best_bet", "extras",
    "btts",
)  # fmt: skip


def _upcoming_item(c: Candidate, codes: frozenset[str]) -> dict[str, Any] | None:
    pick = strongest_pick(c, codes)
    x = c.probabilities.get("1x2") or {}
    if pick is None or not x:
        return None
    fav = max(("home", "draw", "away"), key=lambda k: float(x.get(k, 0.0)))
    return {
        **c.info,
        "prediction_id": c.prediction_id,
        "reliability": c.reliability,
        "one_x_two": {k: float(x[k]) for k in ("home", "draw", "away")},
        "favourite": {"pick": FAVOURITE[fav], "probability": float(x[fav])},
        "pick": {
            "market": pick.market.code,
            "pick": pick.market.pick,
            "label": pick.market.label,
            "probability": pick.probability,
        },
    }


def create_coupons_router() -> APIRouter:
    router = APIRouter(tags=["coupons"])

    @router.get("/v1/predictions/upcoming")
    async def upcoming(
        db: DbDep,
        services: ServicesDep,
        user: OptionalUserDep,
        days: Annotated[int, Query(ge=1, le=7)] = 3,
        limit: Annotated[int, Query(ge=1, le=200)] = 24,
    ) -> dict[str, Any]:
        """Henüz başlamamış maçların yayımlanmış tahminleri ve her maçın en olası seçimi.

        ``skipped``: aynı penceredeki tahmini yayımlanmamış maçlar ve nedeni (her maç listelenir;
        model veri yetersizse skor/banko uydurulmaz).

        Bugün başlamamış maç kalmadıysa sıradaki maç günleri gösterilir ("bugün maç yok" boş sayfa
        yerine). Seçim yalnızca paketin açtığı piyasalardan yapılır (kontrol sunucuda)."""
        now = services.clock()
        start = datetime.combine(now.astimezone(TR).date(), time.min, tzinfo=TR).astimezone(UTC)
        candidates = await _candidates(
            db, start=start, end=start + timedelta(days=days), now=now, competition_ids=None
        )
        access = await access_for(db, user.user.id if user else None, now)
        full = access.allows("predictions.markets")
        codes = MARKET_PLAN_CODES if full else BASIC_CODES
        items = [i for c in candidates if (i := _upcoming_item(c, codes)) is not None]
        if items:
            # A–Z protokolü kararları (yüzdesiz özet). Skor ve maç sonucu bankosu herkese açık
            # (ana sayfa: her maça skor + banko); KG, gol çizgileri, yarılar paket hakkıyla.
            from mi_api.predictions.api import decision_for

            ids = [i["prediction_id"] for i in items[:limit]]
            rows = (
                await db.execute(
                    select(Prediction, ModelVersion, Fixture.referee)
                    .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
                    .join(Fixture, Fixture.id == Prediction.fixture_id)
                    .where(Prediction.id.in_(ids))
                )
            ).all()
            by_id = {p.id: decision_for(p, v, ref) for p, v, ref in rows}
            for i in items[:limit]:
                d = by_id.get(i["prediction_id"])
                if d is not None:
                    dec = {
                        "play": d["play"],
                        "verdict": d["verdict"],
                        "risk": d["risk"],
                        "candidate": (d.get("candidate") or {}).get("value"),
                        **{k: d["decisions"][k]["value"] for k in d["decisions"]},
                        "extras": d.get("extras", []),
                    }
                    if not full:
                        best = d["decisions"]["best_bet"]
                        dec = {k: dec[k] for k in FREE_DECISION_KEYS}
                        if best.get("market") not in codes:
                            dec["best_bet"] = "ELE"  # 2.5 / KG tercihi paket hakkıyla
                    i["decision"] = dec
        skipped = await _skipped(
            db, start=start, end=start + timedelta(days=days), now=now, limit=limit
        )
        first = min(
            [c.info["kickoff_at"] for c in candidates] + [x["kickoff_at"] for x in skipped],
            default=None,
        )
        return {
            "days": days,
            "today": now.astimezone(TR).date().isoformat(),
            "next_match_day": datetime.fromisoformat(first).astimezone(TR).date().isoformat()
            if first
            else None,
            "markets": sorted(codes),
            "plan": access.plan,
            "items": items[:limit],
            "total": len(items),
            "skipped": skipped,
            "disclaimer": DISCLAIMER,
        }

    @router.post("/v1/coupons/generate")
    async def generate(
        body: GenerateBody, user: UserDep, db: DbDep, services: ServicesDep
    ) -> dict[str, Any]:
        await enforce_limit(services, f"coupon_generate:user:{user.user.id}", 30, 600)
        await flags.require(db, "coupons_enabled")
        access = await access_for(db, user.user.id, services.clock())
        if not access.allows("coupons.enabled"):
            raise plan_required("coupons.enabled")
        max_legs = int(access.get("coupons.max_legs", 0))
        if body.target_odds is None and body.size > max_legs:
            raise ApiError(
                403,
                "plan_limit",
                f"Paketinizde kupon en fazla {access.get('coupons.max_legs')} maç olabilir",
            )
        await consume(
            db,
            user.user.id,
            "coupons.generate",
            access.get("coupons.daily_generate"),
            services.clock(),
        )
        if body.markets and set(body.markets) - MARKET_CODES:
            raise ApiError(422, "unknown_market", "Bilinmeyen piyasa filtresi")
        now = services.clock()
        day = body.day or now.astimezone(TR).date()
        start, end = _bounds(day, body.days)
        candidates = await _candidates(
            db, start=start, end=end, now=now, competition_ids=body.competition_ids
        )
        allowed = frozenset(body.markets) if body.markets else None
        try:
            if body.target_odds is not None:
                picks = build_target(
                    candidates, target=body.target_odds, max_legs=max_legs, markets=allowed
                )
            else:
                picks = build(candidates, profile=body.profile, size=body.size, markets=allowed)
        except CouponError as exc:
            raise ApiError(422, exc.code, str(exc)) from exc
        profile = "target" if body.target_odds is not None else body.profile
        draft = _draft(
            [(p.candidate, p.market.code, p.market.pick, p.probability) for p in picks],
            profile,
        )
        draft["params"] = {
            "date": day.isoformat(),
            "days": body.days,
            "size": len(picks) if body.target_odds is not None else body.size,
            "competition_ids": body.competition_ids,
            "markets": body.markets,
            **({"target_odds": body.target_odds} if body.target_odds is not None else {}),
        }
        if body.target_odds is not None:
            jp = draft["joint_probability"]
            draft["target"] = {
                "requested_odds": body.target_odds,
                "fair_odds": round(1 / jp, 2) if jp > 0 else None,
                "note": (
                    "Model adil oranı = 1 / birleşik olasılık. Bahis şirketlerinin oranları "
                    "kâr payı nedeniyle genellikle daha düşüktür; gerçek oran verisi bağlı "
                    "değil (M-G2)."
                ),
            }
        draft["candidates_considered"] = len(candidates)
        return draft

    @router.post("/v1/coupons/preview")
    async def preview(
        body: SaveBody, user: UserDep, db: DbDep, services: ServicesDep
    ) -> dict[str, Any]:
        """Kullanıcının seçtiği seçimlerle (maç sayfasından "kupona ekle") kupon önizlemesi:
        birleşik olasılık ve Monte Carlo doğrulaması. Kaydetmez."""
        await enforce_limit(services, f"coupon_preview:user:{user.user.id}", 120, 600)
        await flags.require(db, "coupons_enabled")
        _check_plan(await access_for(db, user.user.id, services.clock()), body)
        draft, _ = await _resolve(db, body, services.clock())
        return apply_entered_odds(draft, body.legs)

    @router.post("/v1/coupons", status_code=201)
    async def save(
        body: SaveBody, user: UserDep, db: DbDep, services: ServicesDep, meta: MetaDep
    ) -> dict[str, Any]:
        await enforce_limit(services, f"coupon_save:user:{user.user.id}", 30, 600)
        await flags.require(db, "coupons_enabled")
        _check_plan(await access_for(db, user.user.id, services.clock()), body)
        now = services.clock()
        draft, legs = await _resolve(db, body, now)
        apply_entered_odds(draft, body.legs)
        entered = [leg.odds for leg in body.legs]
        coupon = Coupon(
            user_id=user.user.id,
            created_at=now,
            first_kickoff_at=min(
                datetime.fromisoformat(leg["kickoff_at"]) for leg in draft["legs"]
            ),
            profile=body.profile,
            params={
                **{
                    k: v
                    for k, v in body.params.items()
                    if k in ("date", "days", "size", "competition_ids", "markets", "target_odds")
                },
                **(
                    {"entered_odds": entered, "odds_source": "user_entered_nesine"}
                    if any(entered)
                    else {}
                ),
            },
            legs_count=len(legs),
            joint_probability=draft["joint_probability"],
            evaluation={
                k: draft[k]
                for k in ("joint_probability", "one_in", "monte_carlo", "assumption", "risk")
            },
            status="pending",
        )
        db.add(coupon)
        await db.flush()
        for i, leg in enumerate(draft["legs"]):
            db.add(
                CouponLeg(
                    coupon_id=coupon.id,
                    position=i + 1,
                    prediction_id=leg["prediction_id"],
                    fixture_id=leg["fixture_id"],
                    market=leg["market"],
                    pick=leg["pick"],
                    label=leg["label"],
                    probability=leg["probability"],
                    reliability=leg["reliability"],
                    kickoff_at=datetime.fromisoformat(leg["kickoff_at"]),
                )
            )
        await db.flush()
        await audit.record(
            db,
            "coupon.created",
            actor_type="user",
            actor_id=str(user.user.id),
            target_type="coupon",
            target_id=str(coupon.id),
            ip=meta.ip,
            details={"legs": len(legs), "profile": body.profile},
        )
        return await coupon_view(db, coupon)

    @router.get("/v1/coupons")
    async def my_coupons(
        user: UserDep,
        db: DbDep,
        services: ServicesDep,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
    ) -> dict[str, Any]:
        now = services.clock()
        access = await access_for(db, user.user.id, now)
        since = now - timedelta(days=int(access.get("history.days", 7)))
        coupons = (
            (
                await db.execute(
                    select(Coupon)
                    .where(Coupon.user_id == user.user.id, Coupon.created_at >= since)
                    .order_by(Coupon.created_at.desc(), Coupon.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return {"items": [await coupon_view(db, c) for c in coupons]}

    @router.get("/v1/coupons/{coupon_id}")
    async def my_coupon(coupon_id: int, user: UserDep, db: DbDep) -> dict[str, Any]:
        coupon = await db.get(Coupon, coupon_id)
        if coupon is None or coupon.user_id != user.user.id:
            raise ApiError(404, "not_found", "Kupon bulunamadı")
        return await coupon_view(db, coupon)

    @router.get("/admin/v1/coupons")
    async def admin_coupons(
        db: DbDep,
        _: Principal = Depends(require_permission("coupons.read")),
        status: Literal["pending", "won", "lost", "void"] | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        stmt = select(Coupon)
        if status:
            stmt = stmt.where(Coupon.status == status)
        coupons = (await db.execute(stmt.order_by(Coupon.id.desc()).limit(limit))).scalars().all()
        counts = dict(
            (await db.execute(select(Coupon.status, func.count()).group_by(Coupon.status))).all()
        )
        settled = (
            await db.execute(
                select(
                    func.count(),
                    func.avg(Coupon.joint_probability),
                    func.avg(case((Coupon.status == "won", 1.0), else_=0.0)),
                ).where(Coupon.status.in_(("won", "lost")))
            )
        ).one()
        return {
            "counts": counts,
            "settled": {
                "n": settled[0],
                "mean_predicted": settled[1],
                "observed_win_rate": settled[2],
                "note": (
                    "Beklenen ve gerçekleşen oran ancak "
                    "yeterli sayıda sonuçlanmış kuponla anlamlıdır."
                ),
            }
            if settled[0]
            else None,
            "items": [
                {
                    "id": c.id,
                    "user_id": str(c.user_id) if c.user_id else None,
                    "created_at": c.created_at.isoformat(),
                    "profile": c.profile,
                    "legs": c.legs_count,
                    "joint_probability": c.joint_probability,
                    "status": c.status,
                }
                for c in coupons
            ],
        }

    @router.post("/admin/v1/coupons/settle")
    async def admin_settle(
        db: DbDep,
        services: ServicesDep,
        meta: MetaDep,
        admin: Principal = Depends(require_permission("coupons.manage")),
    ) -> dict[str, int]:
        result = await settle_coupons(db, services.clock())
        await audit.record(
            db,
            "admin.coupons_settled",
            actor_type="admin",
            actor_id=admin.actor_id,
            ip=meta.ip,
            details=result,
        )
        return result

    return router
