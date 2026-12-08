"""Statistiche sulle visualizzazioni, per un utente o per tutto il gruppo, in un periodo opzionale."""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

from watchlog.db import Database

TOP_N = 5

_BASE = "FROM viewing v JOIN movie m ON m.tmdb_id = v.movie_id JOIN users u ON u.id = v.user_id"
_GENRES = "JOIN movie_genre mg ON mg.movie_id = m.tmdb_id JOIN genre g ON g.id = mg.genre_id"
_DIRECTORS = "JOIN movie_director md ON md.movie_id = m.tmdb_id JOIN person p ON p.id = md.person_id"
_SERIES_BASE = (
    "FROM episode_viewing v JOIN episode e ON e.id = v.episode_id "
    "JOIN series s ON s.tmdb_id = e.series_id JOIN users u ON u.id = v.user_id"
)
_SERIES_GENRES = "JOIN series_genre sg ON sg.series_id = s.tmdb_id JOIN genre g ON g.id = sg.genre_id"
_SERIES_CREATORS = "JOIN series_creator sc ON sc.series_id = s.tmdb_id JOIN person p ON p.id = sc.person_id"
_LIVE = "WHERE v.deleted_at IS NULL"


class UnknownUser(Exception):
    pass


@dataclass(frozen=True)
class Rewatch:
    user: str
    title: str
    times: int


@dataclass(frozen=True)
class FilmRuntime:
    title: str
    minutes: int


@dataclass(frozen=True)
class Streak:
    days: int
    start: str  # ISO, primo giorno della serie
    end: str  # ISO, ultimo giorno della serie


@dataclass(frozen=True)
class Record:
    """Il periodo (giorno, settimana, mese o anno) con più visioni, e quante."""

    period: str
    count: int
    start: str  # ISO, primo giorno del periodo
    end: str  # ISO, ultimo giorno del periodo


@dataclass(frozen=True)
class Stats:
    viewings: int
    distinct_films: int
    rewatches: int  # visualizzazioni di un film già visto dallo stesso utente
    runtime_minutes: int
    viewings_without_runtime: int
    average_rating: float | None
    rated_viewings: int
    top_genres: list[tuple[str, int]] = field(default_factory=list)
    top_directors: list[tuple[str, int]] = field(default_factory=list)
    decades: list[tuple[int, int]] = field(default_factory=list)
    per_month: list[tuple[str, int, int]] = field(default_factory=list)  # mese, visualizzazioni, minuti
    most_rewatched: list[Rewatch] = field(default_factory=list)
    average_runtime_minutes: int | None = None
    longest_film: FilmRuntime | None = None
    shortest_film: FilmRuntime | None = None
    longest_streak: Streak | None = None
    weekdays: list[int] = field(default_factory=lambda: [0] * 7)  # da lunedì a domenica
    busiest_days: list[tuple[str, int]] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)  # giorno, settimana, mese, anno


@dataclass(frozen=True)
class UserTotals:
    name: str
    viewings: int
    runtime_minutes: int


@dataclass(frozen=True)
class FilmCount:
    title: str
    views: int
    viewers: int


@dataclass(frozen=True)
class GroupExtras:
    users: list[UserTotals]
    most_watched: list[FilmCount]
    seen_by_all: list[str]


@dataclass(frozen=True)
class SeriesStats:
    episodes: int  # visualizzazioni di episodi
    distinct_episodes: int  # episodi distinti
    distinct_series: int  # serie distinte
    rewatches: int  # episodi rivisti dallo stesso utente
    runtime_minutes: int
    viewings_without_runtime: int
    average_rating: float | None
    rated_viewings: int
    top_genres: list[tuple[str, int]] = field(default_factory=list)
    top_creators: list[tuple[str, int]] = field(default_factory=list)
    decades: list[tuple[int, int]] = field(default_factory=list)
    per_month: list[tuple[str, int, int]] = field(default_factory=list)  # mese, episodi, minuti
    longest_streak: Streak | None = None
    weekdays: list[int] = field(default_factory=lambda: [0] * 7)  # da lunedì a domenica
    busiest_days: list[tuple[str, int]] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)  # giorno, settimana, mese, anno


@dataclass(frozen=True)
class SeriesUserTotals:
    name: str
    episodes: int
    runtime_minutes: int


@dataclass(frozen=True)
class SeriesCount:
    title: str
    episodes: int
    viewers: int


@dataclass(frozen=True)
class SeriesGroupExtras:
    users: list[SeriesUserTotals]
    most_watched: list[SeriesCount]
    seen_by_all: list[str]


def compute_stats(
    db: Database,
    user: str | None = None,
    top_n: int = TOP_N,
    since: date | None = None,
    until: date | None = None,
) -> Stats:
    """Statistiche del gruppo, o di un solo utente se `user` è indicato (nome interno).

    `since` e `until` limitano per data di visione, estremi inclusi.
    """
    if user is not None and not db.query("SELECT 1 FROM users WHERE name = ?", (user,)):
        raise UnknownUser(f"Utente {user!r} non trovato")
    where, params = viewing_filters(user, since, until)
    limited = {**params, "limit": top_n}

    totals = db.query(
        "SELECT COUNT(*) AS views, COUNT(DISTINCT m.tmdb_id) AS films, "
        "COUNT(DISTINCT v.user_id || ':' || m.tmdb_id) AS pairs, "
        "COALESCE(SUM(m.runtime_minutes), 0) AS minutes, COALESCE(SUM(m.runtime_minutes IS NULL), 0) AS missing, "
        f"AVG(m.runtime_minutes) AS avg_runtime, AVG(v.rating) AS rating, COUNT(v.rating) AS rated "
        f"{_BASE} {_LIVE}{where}",
        params,
    )[0]

    return Stats(
        viewings=totals["views"],
        distinct_films=totals["films"],
        rewatches=totals["views"] - totals["pairs"],
        runtime_minutes=totals["minutes"],
        viewings_without_runtime=totals["missing"],
        average_rating=totals["rating"],
        rated_viewings=totals["rated"],
        top_genres=_pairs(
            db,
            f"SELECT g.name AS label, COUNT(*) AS n {_BASE} {_GENRES} {_LIVE}{where} "
            "GROUP BY g.id ORDER BY n DESC, g.name LIMIT :limit",
            limited,
        ),
        top_directors=_pairs(
            db,
            f"SELECT p.name AS label, COUNT(*) AS n {_BASE} {_DIRECTORS} {_LIVE}{where} "
            "GROUP BY p.id ORDER BY n DESC, p.name LIMIT :limit",
            limited,
        ),
        decades=_pairs(
            db,
            f"SELECT (m.year / 10) * 10 AS label, COUNT(*) AS n {_BASE} {_LIVE}{where} AND m.year IS NOT NULL "
            "GROUP BY label ORDER BY label",
            params,
        ),
        per_month=[
            (row["label"], row["n"], row["minutes"])
            for row in db.query(
                "SELECT substr(v.watched_on, 1, 7) AS label, COUNT(*) AS n, "
                f"COALESCE(SUM(m.runtime_minutes), 0) AS minutes {_BASE} {_LIVE}{where} "
                "GROUP BY label ORDER BY label",
                params,
            )
        ],
        most_rewatched=[
            Rewatch(row["user"], row["title"], row["n"])
            for row in db.query(
                f"SELECT u.name AS user, m.title AS title, COUNT(*) AS n {_BASE} {_LIVE}{where} "
                "GROUP BY u.id, m.tmdb_id HAVING n > 1 ORDER BY n DESC, m.title, u.name LIMIT :limit",
                limited,
            )
        ],
        average_runtime_minutes=None if totals["avg_runtime"] is None else round(totals["avg_runtime"]),
        longest_film=_extreme_film(db, where, params, "DESC"),
        shortest_film=_extreme_film(db, where, params, "ASC"),
        longest_streak=_longest_streak(db, where, params),
        weekdays=_weekdays(db, where, params),
        busiest_days=_pairs(
            db,
            f"SELECT v.watched_on AS label, COUNT(*) AS n {_BASE} {_LIVE}{where} "
            "GROUP BY label ORDER BY n DESC, label LIMIT :limit",
            limited,
        ),
        records=_records(db, where, params),
    )


def group_extras(
    db: Database, top_n: int = TOP_N, since: date | None = None, until: date | None = None
) -> GroupExtras:
    where, params = viewing_filters(None, since, until)
    users = [
        UserTotals(row["name"], row["views"], row["minutes"])
        for row in db.query(
            "SELECT u.name AS name, COUNT(*) AS views, COALESCE(SUM(m.runtime_minutes), 0) AS minutes "
            f"{_BASE} {_LIVE}{where} GROUP BY u.id ORDER BY views DESC, u.name",
            params,
        )
    ]
    most_watched = [
        FilmCount(row["title"], row["views"], row["viewers"])
        for row in db.query(
            f"SELECT m.title AS title, COUNT(*) AS views, COUNT(DISTINCT v.user_id) AS viewers "
            f"{_BASE} {_LIVE}{where} GROUP BY m.tmdb_id ORDER BY views DESC, m.title LIMIT :limit",
            {**params, "limit": top_n},
        )
    ]
    seen_by_all = []
    if len(users) > 1:
        seen_by_all = [
            row["title"]
            for row in db.query(
                f"SELECT m.title AS title {_BASE} {_LIVE}{where} GROUP BY m.tmdb_id "
                "HAVING COUNT(DISTINCT v.user_id) = :users ORDER BY m.title",
                {**params, "users": len(users)},
            )
        ]
    return GroupExtras(users, most_watched, seen_by_all)


def compute_series_stats(
    db: Database,
    user: str | None = None,
    top_n: int = TOP_N,
    since: date | None = None,
    until: date | None = None,
) -> SeriesStats:
    """Statistiche delle serie TV, separate da quelle dei film. Stessi filtri (utente, periodo) di `compute_stats`."""
    if user is not None and not db.query("SELECT 1 FROM users WHERE name = ?", (user,)):
        raise UnknownUser(f"Utente {user!r} non trovato")
    where, params = viewing_filters(user, since, until)
    limited = {**params, "limit": top_n}

    totals = db.query(
        "SELECT COUNT(*) AS views, COUNT(DISTINCT e.id) AS episodes, COUNT(DISTINCT s.tmdb_id) AS series, "
        "COUNT(DISTINCT v.user_id || ':' || e.id) AS pairs, "
        "COALESCE(SUM(e.runtime_minutes), 0) AS minutes, COALESCE(SUM(e.runtime_minutes IS NULL), 0) AS missing, "
        f"AVG(v.rating) AS rating, COUNT(v.rating) AS rated "
        f"{_SERIES_BASE} {_LIVE}{where}",
        params,
    )[0]

    return SeriesStats(
        episodes=totals["views"],
        distinct_episodes=totals["episodes"],
        distinct_series=totals["series"],
        rewatches=totals["views"] - totals["pairs"],
        runtime_minutes=totals["minutes"],
        viewings_without_runtime=totals["missing"],
        average_rating=totals["rating"],
        rated_viewings=totals["rated"],
        top_genres=_pairs(
            db,
            f"SELECT g.name AS label, COUNT(*) AS n {_SERIES_BASE} {_SERIES_GENRES} {_LIVE}{where} "
            "GROUP BY g.id ORDER BY n DESC, g.name LIMIT :limit",
            limited,
        ),
        top_creators=_pairs(
            db,
            f"SELECT p.name AS label, COUNT(*) AS n {_SERIES_BASE} {_SERIES_CREATORS} {_LIVE}{where} "
            "GROUP BY p.id ORDER BY n DESC, p.name LIMIT :limit",
            limited,
        ),
        decades=_pairs(
            db,
            f"SELECT (s.year / 10) * 10 AS label, COUNT(*) AS n {_SERIES_BASE} {_LIVE}{where} AND s.year IS NOT NULL "
            "GROUP BY label ORDER BY label",
            params,
        ),
        per_month=[
            (row["label"], row["n"], row["minutes"])
            for row in db.query(
                "SELECT substr(v.watched_on, 1, 7) AS label, COUNT(*) AS n, "
                f"COALESCE(SUM(e.runtime_minutes), 0) AS minutes {_SERIES_BASE} {_LIVE}{where} "
                "GROUP BY label ORDER BY label",
                params,
            )
        ],
        longest_streak=_longest_streak(db, where, params, base=_SERIES_BASE),
        weekdays=_weekdays(db, where, params, base=_SERIES_BASE),
        busiest_days=_pairs(
            db,
            f"SELECT v.watched_on AS label, COUNT(*) AS n {_SERIES_BASE} {_LIVE}{where} "
            "GROUP BY label ORDER BY n DESC, label LIMIT :limit",
            limited,
        ),
        records=_records(db, where, params, base=_SERIES_BASE),
    )


def series_group_extras(
    db: Database, top_n: int = TOP_N, since: date | None = None, until: date | None = None
) -> SeriesGroupExtras:
    where, params = viewing_filters(None, since, until)
    users = [
        SeriesUserTotals(row["name"], row["views"], row["minutes"])
        for row in db.query(
            "SELECT u.name AS name, COUNT(*) AS views, COALESCE(SUM(e.runtime_minutes), 0) AS minutes "
            f"{_SERIES_BASE} {_LIVE}{where} GROUP BY u.id ORDER BY views DESC, u.name",
            params,
        )
    ]
    most_watched = [
        SeriesCount(row["title"], row["views"], row["viewers"])
        for row in db.query(
            f"SELECT s.title AS title, COUNT(*) AS views, COUNT(DISTINCT v.user_id) AS viewers "
            f"{_SERIES_BASE} {_LIVE}{where} GROUP BY s.tmdb_id ORDER BY views DESC, s.title LIMIT :limit",
            {**params, "limit": top_n},
        )
    ]
    seen_by_all = []
    if len(users) > 1:
        seen_by_all = [
            row["title"]
            for row in db.query(
                f"SELECT s.title AS title {_SERIES_BASE} {_LIVE}{where} GROUP BY s.tmdb_id "
                "HAVING COUNT(DISTINCT v.user_id) = :users ORDER BY s.title",
                {**params, "users": len(users)},
            )
        ]
    return SeriesGroupExtras(users, most_watched, seen_by_all)


def compute_all_stats(
    db: Database,
    user: str | None = None,
    top_n: int = TOP_N,
    since: date | None = None,
    until: date | None = None,
) -> Stats:
    """Film e serie sommati in un'unica vista (`tipo=tutto`). Stessi filtri delle statistiche separate."""
    film = compute_stats(db, user, top_n, since, until)
    series = compute_series_stats(db, user, top_n, since, until)
    rated = film.rated_viewings + series.rated_viewings
    average = None
    if rated:
        film_total = (film.average_rating or 0.0) * film.rated_viewings
        series_total = (series.average_rating or 0.0) * series.rated_viewings
        average = (film_total + series_total) / rated
    return Stats(
        viewings=film.viewings + series.episodes,
        distinct_films=film.distinct_films + series.distinct_series,
        rewatches=film.rewatches + series.rewatches,
        runtime_minutes=film.runtime_minutes + series.runtime_minutes,
        viewings_without_runtime=film.viewings_without_runtime + series.viewings_without_runtime,
        average_rating=average,
        rated_viewings=rated,
        top_genres=_merge_pairs(film.top_genres, series.top_genres, top_n),
        top_directors=_merge_pairs(film.top_directors, series.top_creators, top_n),
        decades=_merge_decades(film.decades, series.decades),
        per_month=_merge_months(film.per_month, series.per_month),
        most_rewatched=film.most_rewatched,
        average_runtime_minutes=film.average_runtime_minutes,
        longest_film=film.longest_film,
        shortest_film=film.shortest_film,
        longest_streak=_combined_streak(db, user, since, until),
        weekdays=[f + s for f, s in zip(film.weekdays, series.weekdays)],
        busiest_days=_merge_pairs(film.busiest_days, series.busiest_days, top_n),
        records=_combined_records(db, user, since, until),
    )


def all_group_extras(
    db: Database, top_n: int = TOP_N, since: date | None = None, until: date | None = None
) -> GroupExtras:
    """Classifiche di film e serie sommate: utenti, titoli più visti e visti da tutti."""
    films = group_extras(db, top_n, since, until)
    series = series_group_extras(db, top_n, since, until)
    users: dict[str, UserTotals] = {}
    for row in films.users:
        users[row.name] = UserTotals(row.name, row.viewings, row.runtime_minutes)
    for row in series.users:
        previous = users.get(row.name)
        users[row.name] = (
            UserTotals(row.name, row.episodes, row.runtime_minutes)
            if previous is None
            else UserTotals(row.name, previous.viewings + row.episodes, previous.runtime_minutes + row.runtime_minutes)
        )
    watched: dict[str, FilmCount] = {}
    for row in films.most_watched:
        watched[row.title] = FilmCount(row.title, row.views, row.viewers)
    for row in series.most_watched:
        previous = watched.get(row.title)
        watched[row.title] = (
            FilmCount(row.title, row.episodes, row.viewers)
            if previous is None
            else FilmCount(row.title, previous.views + row.episodes, previous.viewers + row.viewers)
        )
    return GroupExtras(
        users=sorted(users.values(), key=lambda row: (-row.viewings, row.name)),
        most_watched=sorted(watched.values(), key=lambda row: (-row.views, row.title))[:top_n],
        seen_by_all=sorted(set(films.seen_by_all) | set(series.seen_by_all)),
    )


def _combined_days(db: Database, user: str | None, since: date | None, until: date | None) -> list[tuple[date, int]]:
    """I giorni con il numero di visioni (film + episodi), sommati per data."""
    where, params = viewing_filters(user, since, until)
    counts: dict[date, int] = {}
    for base in (_BASE, _SERIES_BASE):
        for row in db.query(f"SELECT v.watched_on AS day, COUNT(*) AS n {base} {_LIVE}{where} GROUP BY day", params):
            day = date.fromisoformat(row["day"])
            counts[day] = counts.get(day, 0) + row["n"]
    return sorted(counts.items())


def _combined_records(db: Database, user: str | None, since: date | None, until: date | None) -> list[Record]:
    return _records_from_days(_combined_days(db, user, since, until))


def _combined_streak(db: Database, user: str | None, since: date | None, until: date | None) -> Streak | None:
    where, params = viewing_filters(user, since, until)
    days: set[date] = set()
    for base in (_BASE, _SERIES_BASE):
        for row in db.query(f"SELECT DISTINCT v.watched_on AS day {base} {_LIVE}{where} ORDER BY day", params):
            days.add(date.fromisoformat(row["day"]))
    return _streak_from_days(sorted(days))


def _merge_pairs(left: list[tuple[str, int]], right: list[tuple[str, int]], limit: int) -> list[tuple[str, int]]:
    totals: dict[str, int] = {}
    for label, count in [*left, *right]:
        totals[label] = totals.get(label, 0) + count
    return sorted(totals.items(), key=lambda item: (-item[1], item[0]))[:limit]


def _merge_decades(left: list[tuple[int, int]], right: list[tuple[int, int]]) -> list[tuple[int, int]]:
    totals: dict[int, int] = {}
    for decade, count in [*left, *right]:
        totals[decade] = totals.get(decade, 0) + count
    return sorted(totals.items())


def _merge_months(
    left: list[tuple[str, int, int]], right: list[tuple[str, int, int]]
) -> list[tuple[str, int, int]]:
    totals: dict[str, tuple[int, int]] = {}
    for month, count, minutes in [*left, *right]:
        previous = totals.get(month, (0, 0))
        totals[month] = (previous[0] + count, previous[1] + minutes)
    return [(month, count, minutes) for month, (count, minutes) in sorted(totals.items())]


def viewing_filters(user: str | None, since: date | None, until: date | None) -> tuple[str, dict]:
    clauses, params = [], {}
    if user is not None:
        clauses.append("u.name = :user")
        params["user"] = user
    if since is not None:
        clauses.append("v.watched_on >= :since")
        params["since"] = since.isoformat()
    if until is not None:
        clauses.append("v.watched_on <= :until")
        params["until"] = until.isoformat()
    return "".join(f" AND {clause}" for clause in clauses), params


def _pairs(db: Database, sql: str, params: dict) -> list[tuple]:
    return [(row["label"], row["n"]) for row in db.query(sql, params)]


def _extreme_film(db: Database, where: str, params: dict, direction: str) -> FilmRuntime | None:
    rows = db.query(
        f"SELECT m.title AS title, m.runtime_minutes AS minutes {_BASE} {_LIVE}{where} "
        f"AND m.runtime_minutes IS NOT NULL ORDER BY m.runtime_minutes {direction}, m.title LIMIT 1",
        params,
    )
    return FilmRuntime(rows[0]["title"], rows[0]["minutes"]) if rows else None


def _weekdays(db: Database, where: str, params: dict, base: str = _BASE) -> list[int]:
    counts = [0] * 7
    rows = db.query(
        f"SELECT CAST(strftime('%w', v.watched_on) AS INTEGER) AS sunday_first, COUNT(*) AS n "
        f"{base} {_LIVE}{where} GROUP BY sunday_first",
        params,
    )
    for row in rows:
        counts[(row["sunday_first"] + 6) % 7] = row["n"]  # SQLite conta da domenica, noi da lunedì
    return counts


def _records(db: Database, where: str, params: dict, base: str = _BASE) -> list[Record]:
    """Il giorno, la settimana (da lunedì a domenica), il mese e l'anno con più visioni; a parità vince il primo."""
    days = [
        (date.fromisoformat(row["day"]), row["n"])
        for row in db.query(f"SELECT v.watched_on AS day, COUNT(*) AS n {base} {_LIVE}{where} GROUP BY day", params)
    ]
    return _records_from_days(days)


def _records_from_days(days: list[tuple[date, int]]) -> list[Record]:
    spans = {
        "giorno": lambda day: (day, day),
        "settimana": lambda day: (day - timedelta(days=day.weekday()), day + timedelta(days=6 - day.weekday())),
        "mese": lambda day: (day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])),
        "anno": lambda day: (date(day.year, 1, 1), date(day.year, 12, 31)),
    }
    records = []
    for period, span in spans.items():
        totals: dict[tuple[date, date], int] = {}
        for day, count in days:
            totals[span(day)] = totals.get(span(day), 0) + count
        if totals:
            (start, end), count = min(totals.items(), key=lambda item: (-item[1], item[0]))
            records.append(Record(period, count, start.isoformat(), end.isoformat()))
    return records


def _longest_streak(db: Database, where: str, params: dict, base: str = _BASE) -> Streak | None:
    days = [
        date.fromisoformat(row["day"])
        for row in db.query(f"SELECT DISTINCT v.watched_on AS day {base} {_LIVE}{where} ORDER BY day", params)
    ]
    return _streak_from_days(days)


def _streak_from_days(days: list[date]) -> Streak | None:
    """La serie più lunga di giorni di calendario consecutivi, contando ogni giorno una sola volta."""
    best: tuple[int, date, date] | None = None
    run_start = previous = None
    for day in days:
        if previous is None or day - previous != timedelta(days=1):
            run_start = day
        previous = day
        length = (day - run_start).days + 1
        if best is None or length > best[0]:
            best = (length, run_start, day)
    return None if best is None else Streak(best[0], best[1].isoformat(), best[2].isoformat())
