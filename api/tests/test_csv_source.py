"""İkinci ücretsiz kaynak: football-data.co.uk CSV (Süper Lig + ek ligler).

Örnek dosyalar gerçek kaynaktan alınmış kısa kesitlerdir (tests/samples/fdcouk)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from conftest import make_settings
from mi_api.db import Database
from mi_api.football import csv_source as cs
from mi_api.football.quality import freshness
from mi_api.scheduler import build_jobs

SAMPLES = Path(__file__).parent / "samples" / "fdcouk"


def _raw(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def test_parse_main_results_and_upcoming() -> None:
    played = cs.parse_main("T1", 2026, _raw("T1_2627.csv"))
    assert len(played) == 5 and all(f.status == "finished" for f in played)
    gs = played[0]
    assert (gs.home.name, gs.away.name) == ("Galatasaray", "Corum")
    assert (gs.goals.home, gs.goals.away, gs.halftime.home, gs.halftime.away) == (2, 2, 0, 0)
    # 14/08/2026 19:30 İngiltere yaz saati (BST, UTC+1) → 18:30 UTC.
    assert gs.kickoff_at == datetime(2026, 8, 14, 18, 30, tzinfo=UTC)
    assert gs.season.label == "2026/27" and gs.competition.name == "Süper Lig"
    assert gs.external_id == "T1:20260814:Galatasaray:Corum"
    # fixtures.csv: yalnızca istenen lig, sonuçsuz "scheduled".
    up = cs.parse_main("T1", 2026, _raw("fixtures.csv"), upcoming=True)
    assert [(f.home.name, f.status, f.goals.home) for f in up] == [
        ("Galatasaray", "scheduled", None)
    ]
    assert cs.parse_main("E2", 2026, _raw("fixtures.csv"), upcoming=True)


def test_parse_extra_seasons_and_no_halftime() -> None:
    rows = cs.parse_extra("ARG", _raw("ARG.csv"), since_year=2020)
    assert len(rows) == 2  # 2012/13 satırları süzüldü
    assert rows[0].season.label == "2026" and rows[0].halftime.home is None
    assert rows[1].goals.home == 1 and rows[1].status == "finished"


def test_season_code() -> None:
    assert cs.season_code(2026) == "2627" and cs.season_code(1999) == "9900"
    assert cs.season_start(datetime(2026, 12, 2).date()) == 2026
    assert cs.season_start(datetime(2027, 3, 1).date()) == 2026


async def test_import_all_idempotent_and_active(dsn: str, sql: psycopg.Connection[Any]) -> None:
    files = {
        f"{cs.BASE}/mmz4281/2627/T1.csv": _raw("T1_2627.csv"),
        f"{cs.BASE}/fixtures.csv": _raw("fixtures.csv"),
        f"{cs.BASE}/new/ARG.csv": _raw("ARG.csv"),
        f"{cs.BASE}/new_league_fixtures.csv": b"Country,League,Date,Time,Home,Away\n",
    }
    calls: list[str] = []

    async def fetch(url: str) -> bytes:
        calls.append(url)
        if url not in files:
            raise FileNotFoundError(url)  # eski sezon dosyası yok: o lig yine de devam eder
        return files[url]

    now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    db = Database(dsn, pool_size=1)
    try:
        for _ in range(2):  # ikinci çalıştırma kopya üretmez
            async with db.session() as s:
                out = await cs.import_all(s, fetch, now, leagues=["T1", "ARG", "XX"], seasons=2)
        assert out["fixtures"]["T1"] == 6 and out["fixtures"]["ARG"] == 2
        assert out["errors"] == {"T1:2025": "FileNotFoundError"}  # 2025/26 dosyası örnekte yok
    finally:
        await db.close()
    n = sql.execute(
        "SELECT count(*) FROM football_fixtures WHERE provider = %s", (cs.PROVIDER,)
    ).fetchone()[0]
    assert n == 8  # T1: 5 sonuç + 1 yaklaşan; ARG: 2 sonuç (2012/13 satırları süzüldü)
    comps = sql.execute(
        "SELECT external_id, name, is_active FROM football_competitions WHERE provider = %s ORDER BY 1",
        (cs.PROVIDER,),
    ).fetchall()
    assert comps == [("ARG", "Arjantin Liga Profesional", True), ("T1", "Süper Lig", True)]


async def test_old_scheduled_marked_postponed(dsn: str, sql: psycopg.Connection[Any]) -> None:
    async def fetch(url: str) -> bytes:
        if url.endswith("fixtures.csv") and "new_league" not in url:
            return _raw("fixtures.csv")
        raise FileNotFoundError(url)

    db = Database(dsn, pool_size=1)
    try:
        async with db.session() as s:
            await cs.import_all(s, fetch, datetime(2026, 12, 2, tzinfo=UTC), leagues=["T1"])
        # Maç tarihi geçti ve sonuç gelmedi (kaynakta tarihi değişti): 4 gün sonra "ertelendi".
        async with db.session() as s:
            await cs.import_all(s, fetch, datetime(2026, 12, 12, tzinfo=UTC), leagues=["T1"])
    finally:
        await db.close()
    status = sql.execute(
        "SELECT status FROM football_fixtures WHERE provider = %s", (cs.PROVIDER,)
    ).fetchone()[0]
    assert status == "postponed"


def test_file_source_staleness() -> None:
    now = datetime(2026, 12, 2, 12, tzinfo=UTC)
    ko = now + timedelta(hours=5)
    fetched = now - timedelta(hours=3)
    # Birincil kaynakta 24 saat içindeki maç 1 saatten eskiyse bayat; dosya kaynağında 30 saat.
    assert freshness("scheduled", ko, fetched, now)["stale"] is True
    assert freshness("scheduled", ko, fetched, now, cs.PROVIDER)["stale"] is False
    assert freshness("scheduled", ko, now - timedelta(hours=31), now, cs.PROVIDER)["stale"] is True


def test_scheduler_csv_jobs_only_when_configured(dsn: str) -> None:
    base = {"football_provider": "football_data", "football_api_key": "k"}
    names = {j.name for j in build_jobs(make_settings(dsn, **base))}
    assert "csv-fixtures" not in names
    names = {j.name for j in build_jobs(make_settings(dsn, **base, football_csv_leagues="T1,ARG"))}
    assert {"csv-fixtures", "csv-results"} <= names
