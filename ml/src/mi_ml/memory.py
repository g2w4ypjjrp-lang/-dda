"""Takım ve lig hafızası (Faz 2 öğrenme).

Sonuçlanmış gerçek maçlardan (90' skoru, ilk yarı skoru, tarih, iç saha/deplasman, rakip gücü)
her takım için davranış profili ve her lig için lig profili üretir:

- skor durumu senaryoları: ilk yarıyı önde / geride / berabere bitirince maç nasıl bitiyor,
  iki farkla önde, ilk yarıda gol yiyince veya atamayınca ikinci yarı,
- ilk yarı / ikinci yarı gol atma-yeme,
- iç saha / deplasman, rakip gücüne (maç öncesi Elo) göre, dinlenme süresine göre performans,
- sezonluk değişim, gol alışkanlıkları (KG, 2.5 üst, gol yememe, gol atamama).

Profiller sürümlüdür: veri değişmediyse yeni anlık görüntü yazılmaz (``profile_hash``); yazılan
anlık görüntü değiştirilemez. Davranış cümleleri yalnızca yeterli örnek (``MIN_N``) ve lig
ortalamasından belirgin fark varsa üretilir; sayılarla (ör. "14 maçın 11'i") yazılır.

Kaynakta olmayan alanlar (dakika bazlı gol zamanı, oyuncu, teknik direktör, hava, seyahat)
``unavailable`` listesinde açıkça belirtilir; uydurulmaz.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from mi_api.football.models import Fixture, Season
from mi_api.predictions.models import LeagueProfile, TeamProfile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mi_ml.dixon_coles import MatchRecord
from mi_ml.elo import Elo

MIN_N = 8  # bir davranış cümlesi için en az örnek
WINDOW = 120  # takım başına son N maç (≈ 3 sezon)
REFRESH = timedelta(hours=6)
UNAVAILABLE = [
    "Dakika bazlı gol zamanları (ilk/son 15 dakika, uzatmalar)",
    "Oyuncu, kadro ve eksik oyuncu senaryoları",
    "Teknik direktör ve taktik değişiklikleri",
    "Hava, zemin, rakım ve seyahat",
]


@dataclass(frozen=True)
class Game:
    kickoff_at: datetime
    competition_id: int
    season: int
    home: bool
    team: int
    opp: int
    gf: int
    ga: int
    ht_gf: int | None
    ht_ga: int | None
    own_elo: float
    opp_elo: float
    rest_days: float | None

    @property
    def points(self) -> int:
        return 3 if self.gf > self.ga else 1 if self.gf == self.ga else 0

    @property
    def has_ht(self) -> bool:
        return self.ht_gf is not None and self.ht_ga is not None and self.ht_gf <= self.gf


def load_games(session: Session) -> list[Game]:
    """Tüm sonuçlanmış maçlar, kronolojik; maç öncesi Elo ve dinlenme günüyle (her iki taraf)."""
    rows = session.execute(
        select(Fixture, Season.competition_id, Season.year)
        .join(Season, Season.id == Fixture.season_id)
        .where(Fixture.status == "finished")
        .order_by(Fixture.kickoff_at, Fixture.id)
    ).all()
    elo = Elo()
    last: dict[int, datetime] = {}
    out: list[Game] = []
    for fx, comp, year in rows:
        h = fx.ft_home if fx.ft_home is not None else fx.home_goals
        a = fx.ft_away if fx.ft_away is not None else fx.away_goals
        if h is None or a is None:
            continue
        hid, aid = fx.home_team_id, fx.away_team_id
        pre_h, pre_a = elo.update(MatchRecord(fx.kickoff_at, str(hid), str(aid), int(h), int(a)))
        ht_ok = fx.ht_home is not None and fx.ht_away is not None
        for team, opp, home, gf, ga, hgf, hga, own, oe in (
            (hid, aid, True, h, a, fx.ht_home, fx.ht_away, pre_h, pre_a),
            (aid, hid, False, a, h, fx.ht_away, fx.ht_home, pre_a, pre_h),
        ):
            prev = last.get(team)
            rest = (fx.kickoff_at - prev).total_seconds() / 86400 if prev else None
            last[team] = fx.kickoff_at
            out.append(
                Game(
                    fx.kickoff_at,
                    comp,
                    year,
                    home,
                    team,
                    opp,
                    int(gf),
                    int(ga),
                    hgf if ht_ok else None,
                    hga if ht_ok else None,
                    own,
                    oe,
                    rest,
                )
            )
    return out


def _block(games: list[Game]) -> dict[str, Any]:
    n = len(games)
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "won": sum(g.gf > g.ga for g in games),
        "drawn": sum(g.gf == g.ga for g in games),
        "lost": sum(g.gf < g.ga for g in games),
        "ppg": round(sum(g.points for g in games) / n, 2),
        "gf": round(sum(g.gf for g in games) / n, 2),
        "ga": round(sum(g.ga for g in games) / n, 2),
    }


def _scenarios(games: list[Game]) -> dict[str, Any]:
    ht = [g for g in games if g.has_ht]
    lead = [g for g in ht if g.ht_gf > g.ht_ga]  # type: ignore[operator]
    trail = [g for g in ht if g.ht_gf < g.ht_ga]  # type: ignore[operator]
    conceded_h1 = [g for g in ht if (g.ht_ga or 0) > 0]
    blank_h1 = [g for g in ht if g.ht_gf == 0]
    return {
        "ht_lead": _block(lead),
        "ht_lead2": _block([g for g in lead if g.ht_gf - g.ht_ga >= 2]),  # type: ignore[operator]
        "ht_level": _block([g for g in ht if g.ht_gf == g.ht_ga]),
        "ht_trail": _block(trail),
        "ht_trail2": _block([g for g in trail if g.ht_ga - g.ht_gf >= 2]),  # type: ignore[operator]
        "conceded_h1": {
            "n": len(conceded_h1),
            "scored_h2": sum(g.gf - (g.ht_gf or 0) > 0 for g in conceded_h1),
        },
        "blank_h1": {
            "n": len(blank_h1),
            "scored_h2": sum(g.gf > 0 for g in blank_h1),
        },
    }


def _halves(games: list[Game]) -> dict[str, Any]:
    ht = [g for g in games if g.has_ht]
    n = len(ht)
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "h1_gf": round(sum(g.ht_gf or 0 for g in ht) / n, 2),
        "h1_ga": round(sum(g.ht_ga or 0 for g in ht) / n, 2),
        "h2_gf": round(sum(g.gf - (g.ht_gf or 0) for g in ht) / n, 2),
        "h2_ga": round(sum(g.ga - (g.ht_ga or 0) for g in ht) / n, 2),
    }


def _goals(games: list[Game]) -> dict[str, int]:
    return {
        "n": len(games),
        "btts": sum(g.gf > 0 and g.ga > 0 for g in games),
        "over25": sum(g.gf + g.ga > 2 for g in games),
        "clean_sheets": sum(g.ga == 0 for g in games),
        "failed_to_score": sum(g.gf == 0 for g in games),
    }


def team_profile(games: list[Game]) -> dict[str, Any]:
    recent = games[-WINDOW:]
    seasons: dict[int, list[Game]] = defaultdict(list)
    for g in recent:
        seasons[g.season].append(g)
    return {
        "matches": len(recent),
        "home": _block([g for g in recent if g.home]),
        "away": _block([g for g in recent if not g.home]),
        "halves": _halves(recent),
        "scenarios": _scenarios(recent),
        "strength": {
            "strong": _block([g for g in recent if g.opp_elo > g.own_elo + 50]),
            "similar": _block([g for g in recent if abs(g.opp_elo - g.own_elo) <= 50]),
            "weak": _block([g for g in recent if g.opp_elo < g.own_elo - 50]),
        },
        "rest": {
            "short": _block([g for g in recent if g.rest_days is not None and g.rest_days <= 3.5]),
            "normal": _block(
                [g for g in recent if g.rest_days is not None and 3.5 < g.rest_days < 6.5]
            ),
            "long": _block([g for g in recent if g.rest_days is not None and g.rest_days >= 6.5]),
        },
        "seasons": {str(y): _block(gs) for y, gs in sorted(seasons.items())[-3:]},
        "goals": _goals(recent),
        "unavailable": UNAVAILABLE,
    }


def league_profile(games: list[Game]) -> dict[str, Any]:
    """Lig ortalamaları (yalnızca ev sahibi satırları: her maç bir kez)."""
    home = [g for g in games if g.home]
    n = len(home)
    ht = [g for g in home if g.has_ht]
    goals = sum(g.gf + g.ga for g in home)
    h1 = sum((g.ht_gf or 0) + (g.ht_ga or 0) for g in ht)
    both = [g for g in games if g.has_ht]
    lead = [g for g in both if g.ht_gf > g.ht_ga]  # type: ignore[operator]
    trail = [g for g in both if g.ht_gf < g.ht_ga]  # type: ignore[operator]
    return {
        "matches": n,
        "avg_goals": round(goals / n, 2) if n else None,
        "home_won": sum(g.gf > g.ga for g in home),
        "drawn": sum(g.gf == g.ga for g in home),
        "away_won": sum(g.gf < g.ga for g in home),
        "first_half_goal_share": round(h1 / sum(g.gf + g.ga for g in ht), 3) if ht else None,
        "lead_hold": round(sum(g.gf > g.ga for g in lead) / len(lead), 3) if lead else None,
        "comeback": round(sum(g.gf >= g.ga for g in trail) / len(trail), 3) if trail else None,
        "btts": sum(g.gf > 0 and g.ga > 0 for g in home),
        "over25": sum(g.gf + g.ga > 2 for g in home),
    }


def traits(p: dict[str, Any], league: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Davranış cümleleri: yalnızca yeterli örnek ve lig ortalamasından belirgin farkla."""
    out: list[dict[str, Any]] = []
    sc = p["scenarios"]
    lg = league or {}

    def add(key: str, text: str, n: int) -> None:
        out.append({"key": key, "text": text, "n": n})

    lead = sc["ht_lead"]
    if lead["n"] >= MIN_N and lg.get("lead_hold") is not None:
        rate = lead["won"] / lead["n"]
        if rate >= lg["lead_hold"] + 0.08:
            add(
                "lead_hold",
                f"İlk yarıyı önde bitirdiği {lead['n']} maçın {lead['won']}'ini "
                "kazandı; skoru koruma konusunda lig ortalamasından iyi.",
                lead["n"],
            )
        elif rate <= lg["lead_hold"] - 0.08:
            lost = lead["n"] - lead["won"]
            add(
                "lead_drop",
                f"İlk yarıyı önde bitirdiği {lead['n']} maçın {lost}'inde puan "
                "kaybetti; öndeyken puan bırakma eğilimi var.",
                lead["n"],
            )
    trail = sc["ht_trail"]
    if trail["n"] >= MIN_N and lg.get("comeback") is not None:
        saved = trail["won"] + trail["drawn"]
        rate = saved / trail["n"]
        if rate >= lg["comeback"] + 0.08:
            add(
                "comeback",
                f"İlk yarıyı geride bitirdiği {trail['n']} maçın {saved}'inde "
                "kaybetmedi; geri dönüş gücü lig ortalamasının üstünde.",
                trail["n"],
            )
        elif rate <= lg["comeback"] - 0.08:
            add(
                "no_comeback",
                f"İlk yarıyı geride bitirdiği {trail['n']} maçın "
                f"{trail['lost']}'ini kaybetti; geriye düşünce toparlanamıyor.",
                trail["n"],
            )
    hv = p["halves"]
    if hv["n"] >= MIN_N:
        if hv["h2_gf"] >= hv["h1_gf"] * 1.35 and hv["h2_gf"] - hv["h1_gf"] >= 0.25:
            add(
                "second_half_attack",
                f"Gollerini daha çok ikinci yarıda atıyor (maç başı ilk yarı "
                f"{hv['h1_gf']}, ikinci yarı {hv['h2_gf']}; {hv['n']} maç).",
                hv["n"],
            )
        if hv["h2_ga"] >= hv["h1_ga"] * 1.35 and hv["h2_ga"] - hv["h1_ga"] >= 0.25:
            add(
                "second_half_leak",
                f"Gollerini daha çok ikinci yarıda yiyor (ilk yarı "
                f"{hv['h1_ga']}, ikinci yarı {hv['h2_ga']}; {hv['n']} maç).",
                hv["n"],
            )
    home, away = p["home"], p["away"]
    if home["n"] >= MIN_N and away["n"] >= MIN_N and home["ppg"] - away["ppg"] >= 0.6:
        add(
            "home_strong",
            f"İç sahada çok daha güçlü: iç saha maç başı {home['ppg']} puan, "
            f"deplasman {away['ppg']} puan.",
            home["n"] + away["n"],
        )
    st = p["strength"]["strong"]
    if st["n"] >= MIN_N:
        if st["ppg"] >= 1.5:
            add(
                "big_games",
                f"Kendinden güçlü rakiplere karşı iyi: {st['n']} maçta {st['won']} "
                f"galibiyet, {st['drawn']} beraberlik.",
                st["n"],
            )
        elif st["ppg"] <= 0.6:
            add(
                "struggles_big",
                f"Kendinden güçlü rakiplere karşı zorlanıyor: {st['n']} maçta "
                f"yalnızca {st['won']} galibiyet.",
                st["n"],
            )
    rs, rl = p["rest"]["short"], p["rest"]["long"]
    if rs["n"] >= 5 and rl["n"] >= 5 and rl["ppg"] - rs["ppg"] >= 0.6:
        add(
            "fatigue",
            f"Üç gün ya da daha az dinlenince düşüyor: kısa arayla maç başı "
            f"{rs['ppg']} puan, uzun dinlenmeyle {rl['ppg']} puan.",
            rs["n"] + rl["n"],
        )
    g = p["goals"]
    if g["n"] >= MIN_N and lg.get("matches"):
        lg_btts = lg["btts"] / lg["matches"]
        if g["btts"] / g["n"] >= lg_btts + 0.12:
            add(
                "btts",
                f"Maçlarında iki taraf da sık gol atıyor: {g['n']} maçın {g['btts']}'inde KG var.",
                g["n"],
            )
        if g["clean_sheets"] / g["n"] >= 0.4:
            add(
                "clean_sheets",
                f"Savunması sağlam: {g['n']} maçın {g['clean_sheets']}'inde gol yemedi.",
                g["n"],
            )
    return out


def _hash(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def learn(session: Session, *, now: datetime, force: bool = False) -> dict[str, Any]:
    """Hafızayı yeniler: değişen takım/lig profillerinin yeni anlık görüntüsünü yazar."""
    last = session.scalar(select(func.max(TeamProfile.computed_at)))
    if not force and last is not None and now - last < REFRESH:
        return {"skipped": True, "reason": "son güncelleme 6 saatten yeni"}
    games = load_games(session)
    by_comp: dict[int, list[Game]] = defaultdict(list)
    by_team: dict[int, list[Game]] = defaultdict(list)
    for g in games:
        by_comp[g.competition_id].append(g)
        by_team[g.team].append(g)
    leagues: dict[int, dict[str, Any]] = {}
    written_leagues = 0
    for comp, gs in by_comp.items():
        lp = league_profile(gs)
        leagues[comp] = lp
        h = _hash(lp)
        if session.scalar(
            select(LeagueProfile.id).where(
                LeagueProfile.competition_id == comp, LeagueProfile.profile_hash == h
            )
        ):
            continue
        session.add(
            LeagueProfile(
                competition_id=comp,
                computed_at=now,
                matches=lp["matches"],
                profile_hash=h,
                profile=lp,
            )
        )
        written_leagues += 1
    written_teams = 0
    for team, gs in by_team.items():
        # Takımın en çok oynadığı lig, karşılaştırma tabanı olur.
        main = max(
            {g.competition_id for g in gs}, key=lambda c: sum(g.competition_id == c for g in gs)
        )
        prof = team_profile(gs)
        prof["league_id"] = main
        prof["traits"] = traits(prof, leagues.get(main))
        h = _hash(prof)
        if session.scalar(
            select(TeamProfile.id).where(TeamProfile.team_id == team, TeamProfile.profile_hash == h)
        ):
            continue
        session.add(
            TeamProfile(
                team_id=team,
                computed_at=now,
                as_of=gs[-1].kickoff_at,
                matches=prof["matches"],
                profile_hash=h,
                profile=prof,
            )
        )
        written_teams += 1
    session.flush()
    return {
        "skipped": False,
        "games": len(games) // 2,
        "teams": len(by_team),
        "team_snapshots_written": written_teams,
        "leagues": len(by_comp),
        "league_snapshots_written": written_leagues,
    }
