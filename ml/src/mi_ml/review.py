"""Maç sonrası otomatik inceleme (tahmin hatalarından öğrenme).

Her sonuçlanmış maç için, maçtan önce yazılmış **son** tahmin kaydı alınır; A–Z kararları aynı
kodla (``mi_api.predictions.decision``) yeniden üretilir, gerçek sonuçla karşılaştırılır ve
hatalar kategorilere ayrılıp nedenleriyle kaydedilir. İnceleme bir kez yazılır, değiştirilemez.

Neden analizi yalnızca elde olan veriyle yapılır (gol beklentisi, sürpriz sonuç, ilk yarı
senaryosu, veri kalitesi). Kadro, oyuncu, taktik ve hava etkisi verisi yoksa bu kategoriler
"değerlendirilemedi" olarak işaretlenir; uydurma neden yazılmaz.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from mi_api.football.models import Fixture, Season
from mi_api.predictions import decision as protocol
from mi_api.predictions.models import (
    ModelVersion,
    Prediction,
    PredictionOutcome,
    PredictionReview,
)
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

CATEGORY = {
    "banko": "Banko tutmadı",
    "result": "Yanlış maç sonucu",
    "score_top3": "Skor ilk 3 adayda yok",
    "first_half_score": "Yanlış ilk yarı skoru",
    "best_bet": "En güçlü bahis tutmadı",
    "candidate": "Aday seçim tutmadı",
    "score": "Yanlış skor tahmini",
    "btts": "Yanlış KG tahmini",
    "first_half": "Yanlış ilk yarı tahmini",
    "second_half": "Yanlış ikinci yarı tahmini",
    "total": "Yanlış toplam gol tahmini",
}
UNASSESSED = (
    "Kadro, oyuncu etkisi, taktik ve hava değerlendirmesi yapılamadı: kaynakta bu veriler yok."
)


def _expected_total(m: list[list[float]]) -> float:
    return sum((i + j) * m[i][j] for i in range(len(m)) for j in range(len(m[i])))


def errors_for(
    pred: Prediction,
    d: dict[str, Any],
    results: dict[str, bool | None],
    ft: tuple[int, int],
    ht: tuple[int, int] | None,
) -> list[dict[str, str]]:
    """Hata kategorileri ve nedenleri (yalnızca elde olan veriden)."""
    h, a = ft
    out: list[dict[str, str]] = []
    probs = pred.probabilities or {}
    x = probs.get("1x2") or {}
    for key, ok in results.items():
        if ok is False:
            reason = ""
            if key == "result" and x:
                fav = max(("home", "draw", "away"), key=lambda k: float(x.get(k, 0)))
                if float(x[fav]) >= 0.55:
                    reason = "Sürpriz sonuç: modelin açık favorisi kazanamadı."
            out.append({"category": CATEGORY[key], "reason": reason})
    if x:
        fav = max(("home", "draw", "away"), key=lambda k: float(x.get(k, 0)))
        real = "home" if h > a else "draw" if h == a else "away"
        if fav != real and results.get("result") is None:
            reason = "Model favorisi kazanamadı."
            if float(x[fav]) >= 0.55:
                reason = "Sürpriz sonuç: modelin açık favorisi kazanamadı."
            out.append({"category": "Yanlış maç sonucu", "reason": reason})
    m = protocol._matrix(probs)
    if m is not None:
        exp = _expected_total(m)
        if abs((h + a) - exp) >= 2:
            more = "çok" if h + a > exp else "az"
            out.append(
                {
                    "category": "Yanlış gol beklentisi",
                    "reason": f"Beklenen toplam gol ≈ {exp:.1f}, gerçekleşen {h + a} "
                    f"(beklenenden {more}).",
                }
            )
    f = pred.features or {}
    if ht is not None:
        hh, ha = ht
        for side, gf, ga, hgf, hga, label in (
            ("h", h, a, hh, ha, "Ev sahibi"),
            ("a", a, h, ha, hh, "Deplasman"),
        ):
            hold = f.get(f"{side}_lead_hold")
            if hgf > hga and gf <= ga and isinstance(hold, int | float) and hold >= 0.7:
                out.append(
                    {
                        "category": "Yanlış senaryo değerlendirmesi",
                        "reason": f"{label} ilk yarıyı önde bitirdi ama kazanamadı; geçmişte "
                        "önde olduğu maçları genelde koruyordu.",
                    }
                )
            back = f.get(f"{side}_comeback")
            if hgf < hga and gf >= ga and isinstance(back, int | float) and back <= 0.25:
                out.append(
                    {
                        "category": "Beklenmeyen maç olayı",
                        "reason": f"{label} geriden gelip kaybetmedi; geçmişte geriye düştüğü "
                        "maçları genelde kaybediyordu.",
                    }
                )
    dq = pred.data_quality or {}
    if dq.get("stale") or min(dq.get("home_history") or 0, dq.get("away_history") or 0) < 10:
        out.append(
            {
                "category": "Veri kalitesi hatası",
                "reason": "Tahmin anında veri bayattı ya da takım geçmişi azdı.",
            }
        )
    if out:
        out.append({"category": "Değerlendirilemeyen", "reason": UNASSESSED})
    # Kararın satır hatalarına kısa neden: gerçek sonuç.
    for e in out:
        if not e["reason"]:
            e["reason"] = f"Gerçek skor {h}-{a}" + (f" (ilk yarı {ht[0]}-{ht[1]})." if ht else ".")
    _ = d
    return out


def review_pending(session: Session, *, now: datetime) -> int:
    """Sonucu yazılmış ama incelenmemiş maçları inceler (maç başına son tahmin kaydı)."""
    reviewed = exists().where(PredictionReview.fixture_id == Fixture.id)
    fixtures = session.execute(
        select(Fixture, Season.competition_id)
        .join(Season, Season.id == Fixture.season_id)
        .where(
            Fixture.status == "finished",
            ~reviewed,
            exists().where(Prediction.fixture_id == Fixture.id),
        )
    ).all()
    count = 0
    for fx, comp in fixtures:
        row = session.execute(
            select(Prediction, ModelVersion, PredictionOutcome)
            .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
            .join(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
            .where(Prediction.fixture_id == fx.id)
            .order_by(Prediction.created_at.desc(), Prediction.id.desc())
            .limit(1)
        ).first()
        if row is None:
            continue  # henüz sonuçlandırılmadı
        pred, version, outcome = row
        d = protocol.decide(
            status=pred.status,
            probabilities=pred.probabilities,
            reliability=pred.reliability,
            features=pred.features,
            data_quality=pred.data_quality,
            model_agreement=pred.model_agreement,
            abstain_reasons=pred.abstain_reasons,
            components=version.components,
            referee=fx.referee,
            fixture_id=fx.id,
            similar=(pred.data_snapshot or {}).get("similar"),
            component_probs=pred.components,
        )
        ft = (outcome.home_goals, outcome.away_goals)
        ht = (
            (outcome.ht_home, outcome.ht_away)
            if outcome.ht_home is not None and outcome.ht_away is not None
            else None
        )
        results = protocol.evaluate(d, ft, ht)
        session.add(
            PredictionReview(
                prediction_id=pred.id,
                fixture_id=fx.id,
                competition_id=comp,
                reviewed_at=now,
                decision_version=protocol.VERSION,
                verdict=d["verdict"],
                decisions={
                    **{k: v["value"] for k, v in d["decisions"].items()},
                    "candidate": (d.get("candidate") or {}).get("value"),
                    "score_alternatives": [a["value"] for a in d.get("score_alternatives", [])],
                    "risk": d.get("risk"),
                },
                results=results,
                actual={
                    "home": ft[0],
                    "away": ft[1],
                    "total": ft[0] + ft[1],
                    "ht": list(ht) if ht else None,
                    "second_half": [ft[0] - ht[0], ft[1] - ht[1]] if ht else None,
                },
                errors=errors_for(pred, d, results, ft, ht) if pred.status == "published" else [],
            )
        )
        count += 1
    session.flush()
    return count
