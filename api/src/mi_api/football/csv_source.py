"""İkinci (ücretsiz) veri kaynağı: football-data.co.uk CSV dosyaları.

Birincil sağlayıcının (football-data.org ücretsiz: 12 yarışma) **kapsamadığı** ligleri ekler:
Süper Lig, İngiltere alt ligleri, Almanya 2, İtalya B, İspanya 2, Fransa 2, Belçika, Yunanistan,
İskoçya ve bazı Avrupa/Amerika ligleri. Çakışan ligler (Premier League, Bundesliga, …) burada
yoktur; aynı lig sitede iki kez görünmez.

Kaynak dosyalar (anahtarsız, herkese açık):
- ana ligler, sezon başına: ``mmz4281/{2627}/{KOD}.csv`` (sonuç, ilk yarı, oranlar)
- ek ligler, tüm sezonlar tek dosya: ``new/{KOD}.csv`` (sonuç; ilk yarı yok)
- yaklaşan maçlar: ``fixtures.csv`` (ana ligler), ``new_league_fixtures.csv`` (ek ligler)

Saatler İngiltere saatidir (Europe/London) ve UTC'ye çevrilir. Sonuçlar kaynakta haftada birkaç
kez güncellenir; maçın karneye işlenmesi bu yüzden 1–3 gün gecikebilir (``docs/18`` §19).
Kullanım: veri yalnızca analiz için; kaynak doğruluk garantisi vermez (site uyarısı).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mi_api.football.models import Competition, Fixture, Season
from mi_api.football.providers.base import (
    CompetitionData,
    CountryData,
    FixtureData,
    Score,
    SeasonData,
    TeamData,
)
from mi_api.football.store import FootballStore

PROVIDER = "football_data_co_uk"
BASE = "https://football-data.co.uk"
UK = ZoneInfo("Europe/London")

# Ana ligler (sezon dosyaları; ilk yarı skoru var). Birincil kaynaktaki ligler bilerek yok.
MAIN: dict[str, tuple[str, str]] = {
    "T1": ("Süper Lig", "Turkey"),
    "E2": ("League One", "England"),
    "E3": ("League Two", "England"),
    "EC": ("National League", "England"),
    "SC0": ("Scottish Premiership", "Scotland"),
    "SC1": ("Scottish Championship", "Scotland"),
    "D2": ("2. Bundesliga", "Germany"),
    "I2": ("Serie B", "Italy"),
    "SP2": ("LaLiga 2", "Spain"),
    "F2": ("Ligue 2", "France"),
    "B1": ("Belçika Pro Lig", "Belgium"),
    "G1": ("Yunanistan Süper Lig", "Greece"),
}
# Ek ligler (tek dosyada tüm sezonlar; ilk yarı skoru yok). Brezilya birincil kaynakta var.
EXTRA: dict[str, tuple[str, str]] = {
    "ARG": ("Arjantin Liga Profesional", "Argentina"),
    "AUT": ("Avusturya Bundesliga", "Austria"),
    "DNK": ("Danimarka Superliga", "Denmark"),
    "SWZ": ("İsviçre Super League", "Switzerland"),
    "POL": ("Polonya Ekstraklasa", "Poland"),
    "NOR": ("Norveç Eliteserien", "Norway"),
    "SWE": ("İsveç Allsvenskan", "Sweden"),
    "MEX": ("Meksika Liga MX", "Mexico"),
    "USA": ("ABD MLS", "USA"),
    "JPN": ("Japonya J1 League", "Japan"),
}
# new_league_fixtures.csv "Country" sütunu → ek lig kodu (aynı ülkede tek lig izlenir).
COUNTRY_CODE = {country: code for code, (_, country) in EXTRA.items()}

Fetch = Callable[[str], Awaitable[bytes]]


def season_code(year: int) -> str:
    """2026 → "2627" (sezon Temmuz'da başlar)."""
    return f"{year % 100:02d}{(year + 1) % 100:02d}"


def season_start(day: date) -> int:
    return day.year if day.month >= 7 else day.year - 1


def _rows(raw: bytes) -> list[dict[str, str]]:
    text = raw.decode("utf-8-sig", errors="replace")
    return [
        r for r in csv.DictReader(io.StringIO(text)) if any((v or "").strip() for v in r.values())
    ]


def _kickoff(day: str, time: str | None) -> datetime:
    fmt = "%d/%m/%Y" if len(day.split("/")[-1]) == 4 else "%d/%m/%y"
    local = datetime.strptime(f"{day} {(time or '15:00').strip() or '15:00'}", f"{fmt} %H:%M")
    return local.replace(tzinfo=UK).astimezone(UTC)


def _int(v: str | None) -> int | None:
    try:
        return int(float(v)) if v not in (None, "") else None
    except ValueError:
        return None


@dataclass(frozen=True)
class _League:
    code: str
    name: str
    country: str

    def competition(self) -> CompetitionData:
        return CompetitionData(self.code, self.name, "league", CountryData(self.country))


def _season(year: int, *, calendar: bool = False) -> SeasonData:
    label = str(year) if calendar else f"{year}/{(year + 1) % 100:02d}"
    return SeasonData(year=year, label=label)


def _fixture(
    lg: _League, season: SeasonData, row: dict[str, str], home: str, away: str, *, played: bool,
    fh: str = "FTHG", fa: str = "FTAG", hh: str | None = "HTHG", ha: str | None = "HTAG",
) -> FixtureData | None:  # fmt: skip
    try:
        ko = _kickoff(row["Date"], row.get("Time"))
    except (KeyError, ValueError):
        return None
    gh, ga = (_int(row.get(fh)), _int(row.get(fa))) if played else (None, None)
    finished = played and gh is not None and ga is not None
    ht = Score(_int(row.get(hh)), _int(row.get(ha))) if (finished and hh and ha) else Score()
    return FixtureData(
        external_id=f"{lg.code}:{ko.astimezone(UK):%Y%m%d}:{home}:{away}",
        competition=lg.competition(),
        season=season,
        kickoff_at=ko,
        status="finished" if finished else "scheduled",
        status_detail="FT" if finished else None,
        home=TeamData(f"{lg.code}:{home}", home),
        away=TeamData(f"{lg.code}:{away}", away),
        referee=(row.get("Referee") or "").strip() or None,
        goals=Score(gh, ga) if finished else Score(),
        fulltime=Score(gh, ga) if finished else Score(),
        halftime=ht,
    )


def parse_main(code: str, year: int, raw: bytes, *, upcoming: bool = False) -> list[FixtureData]:
    """Ana lig sezon dosyası (ya da ``fixtures.csv`` satırları, ``upcoming=True``)."""
    name, country = MAIN[code]
    lg = _League(code, name, country)
    out = []
    for r in _rows(raw):
        if upcoming and r.get("Div") != code:
            continue
        home, away = (r.get("HomeTeam") or "").strip(), (r.get("AwayTeam") or "").strip()
        if not home or not away:
            continue
        fx = _fixture(lg, _season(year), r, home, away, played=not upcoming)
        if fx is not None:
            out.append(fx)
    return out


def parse_extra(
    code: str, raw: bytes, *, since_year: int, upcoming: bool = False
) -> list[FixtureData]:
    """Ek lig dosyası (tüm sezonlar) ya da ``new_league_fixtures.csv`` (``upcoming=True``)."""
    name, country = EXTRA[code]
    lg = _League(code, name, country)
    out = []
    for r in _rows(raw):
        if upcoming and COUNTRY_CODE.get((r.get("Country") or "").strip()) != code:
            continue
        home, away = (r.get("Home") or "").strip(), (r.get("Away") or "").strip()
        if not home or not away:
            continue
        if upcoming:
            try:
                ko = _kickoff(r["Date"], r.get("Time"))
            except (KeyError, ValueError):
                continue
            year, cal = ko.year, "/" not in (r.get("Season") or "")
            season = _season(year if cal else season_start(ko.date()), calendar=cal)
        else:
            label = (r.get("Season") or "").strip()
            if not label[:4].isdigit():
                continue
            year, cal = int(label[:4]), "/" not in label
            if year < since_year:
                continue
            season = _season(year, calendar=cal)
        fx = _fixture(
            lg, season, r, home, away, played=not upcoming, fh="HG", fa="AG", hh=None, ha=None
        )
        if fx is not None:
            out.append(fx)
    return out


async def import_all(
    db: AsyncSession,
    fetch: Fetch,
    now: datetime,
    *,
    leagues: Iterable[str],
    seasons: int = 4,
    results: bool = True,
) -> dict[str, Any]:
    """Seçili liglerin sonuçlarını (son ``seasons`` sezon) ve yaklaşan maçlarını içe aktarır.

    ``results=False``: yalnızca yaklaşan maç dosyaları (küçük; saatlik yenileme için)."""
    codes = [c for c in leagues if c in MAIN or c in EXTRA]
    store = FootballStore(db, PROVIDER, now)
    cur = season_start(now.date())
    counts: dict[str, int] = {}
    errors: dict[str, str] = {}

    async def load(code: str, items: list[FixtureData]) -> None:
        for fx in items:
            await store.fixture(fx)
        counts[code] = counts.get(code, 0) + len(items)

    if results:
        for code in codes:
            # Dosya başına hata yakalanır: eksik eski sezon, güncel sezonu engellemez.
            urls = (
                [
                    (y, f"{BASE}/mmz4281/{season_code(y)}/{code}.csv")
                    for y in range(cur - seasons + 1, cur + 1)
                ]
                if code in MAIN
                else [(0, f"{BASE}/new/{code}.csv")]
            )
            for year, url in urls:
                try:
                    raw = await fetch(url)
                    items = (
                        parse_main(code, year, raw)
                        if code in MAIN
                        else parse_extra(code, raw, since_year=cur - seasons)
                    )
                    await load(code, items)
                except Exception as exc:  # bir dosyanın hatası diğerlerini durdurmaz
                    errors[code if year == cur or code in EXTRA else f"{code}:{year}"] = type(
                        exc
                    ).__name__
    main = [c for c in codes if c in MAIN]
    extra = [c for c in codes if c in EXTRA]
    try:
        if main:
            raw = await fetch(f"{BASE}/fixtures.csv")
            for code in main:
                await load(code, parse_main(code, cur, raw, upcoming=True))
        if extra:
            raw = await fetch(f"{BASE}/new_league_fixtures.csv")
            for code in extra:
                await load(code, parse_extra(code, raw, since_year=cur, upcoming=True))
    except Exception as exc:
        errors["fixtures"] = type(exc).__name__
    # Takipte: içe aktarılan ligler tahmin için etkin.
    await db.execute(
        update(Competition)
        .where(Competition.provider == PROVIDER, Competition.external_id.in_(codes))
        .values(is_active=True)
    )
    # Kaynakta tarihi değişen (ertelenen) maç eski kimliğiyle "başlamadı" kalmasın.
    stale_ids = (
        select(Fixture.id)
        .join(Season, Season.id == Fixture.season_id)
        .join(Competition, Competition.id == Season.competition_id)
        .where(
            Competition.provider == PROVIDER,
            Fixture.status.in_(("scheduled", "tbd")),
            Fixture.kickoff_at < now - timedelta(days=4),
        )
    )
    await db.execute(update(Fixture).where(Fixture.id.in_(stale_ids)).values(status="postponed"))
    return {"provider": PROVIDER, "fixtures": counts, "errors": errors}
