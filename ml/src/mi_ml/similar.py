"""Benzer maç bulucu.

Yeni bir maç için geçmişte benzer koşullarda oynanmış maçları bulur ve **gerçek** sonuçlarını
sayar. Benzerlik, maç öncesi bilinen ve sızıntısız özelliklerle ölçülür: güç farkı (Elo), son form,
gol atma/yeme, iç saha avantajı (her zaman ev sahibi perspektifi), dinlenme günü ve davranış
hafızası (öndeyken skor koruma, geri dönüş). Özellikler geçmiş maçlar üzerinden standartlaştırılır;
en yakın ``K`` maç alınır.

Sonuç yardımcı kanıttır; örneklem küçükse ya da benzerlik zayıfsa ``strength`` = "zayıf" olur ve
güçlü kanıt gibi sunulmaz. Kaynakta olmayan koşullar (hava, saha, kadro, teknik direktör) bu
karşılaştırmaya girmez.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from mi_ml.features import FeatureRow

KEYS = (
    "elo_diff", "d_ppg_10", "d_gf_5", "d_ga_5", "h_rest_days", "a_rest_days",
    "d_lead_hold", "d_comeback",
)  # fmt: skip
K = 40
MIN_STRONG = 25  # bu kadar benzer maç ve yakın mesafe yoksa kanıt "zayıf"
MAX_STRONG_DISTANCE = 1.2


def find(history: Sequence[FeatureRow], targets: Sequence[FeatureRow]) -> list[dict[str, Any]]:
    """Her hedef için en yakın ``K`` geçmiş maçın gerçek sonuç sayımları (yüzde değil)."""
    if not history:
        return [{"n": 0, "strength": "veri yok"} for _ in targets]
    raw = np.array([[r.features.get(k, math.nan) for k in KEYS] for r in history], dtype=float)
    mean = np.nanmean(raw, axis=0)
    std = np.nanstd(raw, axis=0)
    usable = ~np.isnan(mean) & (std > 1e-9)
    if not usable.any():
        return [{"n": 0, "strength": "veri yok"} for _ in targets]
    z = (raw[:, usable] - mean[usable]) / std[usable]
    z = np.nan_to_num(z, nan=0.0)  # eksik değer ortalama kabul edilir (uydurma değil: etkisiz)
    goals = np.array([(r.match.home_goals, r.match.away_goals) for r in history], dtype=int)
    out: list[dict[str, Any]] = []
    for t in targets:
        v = np.array([t.features.get(k, math.nan) for k in KEYS], dtype=float)[usable]
        v = np.nan_to_num((v - mean[usable]) / std[usable], nan=0.0)
        dist = np.sqrt(((z - v) ** 2).sum(axis=1) / usable.sum())
        idx = np.argsort(dist)[:K]
        g = goals[idx]
        h, a = g[:, 0], g[:, 1]
        n = len(idx)
        mean_dist = float(dist[idx].mean()) if n else math.inf
        out.append(
            {
                "n": n,
                "home_won": int((h > a).sum()),
                "drawn": int((h == a).sum()),
                "away_won": int((h < a).sum()),
                "btts": int(((h > 0) & (a > 0)).sum()),
                "over25": int((h + a > 2).sum()),
                "avg_goals": round(float((h + a).mean()), 2) if n else None,
                "mean_distance": round(mean_dist, 3),
                "strength": "güçlü"
                if n >= MIN_STRONG and mean_dist <= MAX_STRONG_DISTANCE
                else "zayıf",
                "compared": [k for k, u in zip(KEYS, usable, strict=True) if u],
            }
        )
    return out
