from datetime import date, datetime

import pytest

from watchlog.config import UserConfig
from watchlog.db import Database
from watchlog.stats import (
    Record,
    Streak,
    UnknownUser,
    compute_series_stats,
    compute_stats,
    group_extras,
    series_group_extras,
)
from watchlog.tmdb import MovieDetails, SeriesDetails

# Database di prova con numeri calcolati a mano.
#
#   mario:  Heat 05/07 (4.5), Heat 01/08 (5), Casino 10/07, Alien 15/08 (3)
#   franco: Heat 06/07 (4),   Alien 16/08,    Sconosciuto 20/08 (senza durata)


def movie(tmdb_id, title, year, runtime, genres=(), directors=()):
    return MovieDetails(tmdb_id, title, title, year, runtime, tuple(genres), tuple(directors))


@pytest.fixture
def db():
    db = Database.in_memory()
    db.sync_users([UserConfig("mario", "Mario Rossi", None), UserConfig("franco", "Franco Rossi", None)])
    db.save_movie(movie(1, "Heat", 1995, 170, [(28, "Azione"), (80, "Crime")], [(488, "Michael Mann")]))
    db.save_movie(movie(2, "Casino", 1995, 178, [(80, "Crime"), (18, "Drammatico")], [(1032, "Martin Scorsese")]))
    db.save_movie(movie(3, "Alien", 1979, 117, [(878, "Fantascienza"), (27, "Horror")], [(578, "Ridley Scott")]))
    db.save_movie(movie(4, "Sconosciuto", 2020, None))
    views = [
        ("mario", 1, date(2026, 7, 5), 4.5),
        ("mario", 1, date(2026, 8, 1), 5.0),
        ("mario", 2, date(2026, 7, 10), None),
        ("mario", 3, date(2026, 8, 15), 3.0),
        ("franco", 1, date(2026, 7, 6), 4.0),
        ("franco", 3, date(2026, 8, 16), None),
        ("franco", 4, date(2026, 8, 20), None),
    ]
    for index, (user, tmdb_id, watched_on, rating) in enumerate(views):
        user_id = db.user_id_by_whatsapp(f"{user.capitalize()} Rossi")
        db.add_viewing(
            user_id=user_id,
            tmdb_id=tmdb_id,
            watched_on=watched_on,
            watched_on_source="body",
            rating=rating,
            sent_at=datetime(2026, 9, 1),
            source_ref=f"ref-{index}",
        )
    return db


class TestTotals:
    def test_group_totals(self, db):
        stats = compute_stats(db)

        assert stats.viewings == 7
        assert stats.distinct_films == 4
        assert stats.rewatches == 1  # Mario ha rivisto Heat; Franco che vede Heat non è una rivisione
        assert stats.runtime_minutes == 170 + 170 + 178 + 117 + 170 + 117
        assert stats.viewings_without_runtime == 1

    def test_user_totals(self, db):
        stats = compute_stats(db, user="mario")

        assert (stats.viewings, stats.distinct_films, stats.rewatches) == (4, 3, 1)
        assert stats.runtime_minutes == 635
        assert stats.viewings_without_runtime == 0

    def test_average_rating_counts_only_rated_viewings(self, db):
        group = compute_stats(db)
        mario = compute_stats(db, user="mario")
        franco = compute_stats(db, user="franco")

        assert (group.rated_viewings, group.average_rating) == (4, pytest.approx(4.125))
        assert (mario.rated_viewings, mario.average_rating) == (3, pytest.approx(12.5 / 3))
        assert (franco.rated_viewings, franco.average_rating) == (1, 4.0)

    def test_no_ratings_means_no_average(self):
        empty = Database.in_memory()

        stats = compute_stats(empty)

        assert (stats.viewings, stats.average_rating, stats.runtime_minutes) == (0, None, 0)

    def test_unknown_user_is_rejected(self, db):
        with pytest.raises(UnknownUser, match="nessuno"):
            compute_stats(db, user="nessuno")

    def test_deleted_viewings_are_not_counted(self, db):
        db._conn.execute("UPDATE viewing SET deleted_at = '2026-09-01' WHERE source_ref = 'ref-0'")

        assert compute_stats(db, user="mario").viewings == 3


class TestBreakdowns:
    def test_top_genres_by_viewings_ties_sorted_by_name(self, db):
        assert compute_stats(db).top_genres == [
            ("Crime", 4),
            ("Azione", 3),
            ("Fantascienza", 2),
            ("Horror", 2),
            ("Drammatico", 1),
        ]

    def test_user_top_genres(self, db):
        assert compute_stats(db, user="mario").top_genres[:2] == [("Crime", 3), ("Azione", 2)]

    def test_top_directors(self, db):
        assert compute_stats(db).top_directors == [("Michael Mann", 3), ("Ridley Scott", 2), ("Martin Scorsese", 1)]

    def test_top_n_limits_the_lists(self, db):
        stats = compute_stats(db, top_n=2)

        assert len(stats.top_genres) == 2
        assert len(stats.top_directors) == 2

    def test_decades_are_chronological_and_skip_unknown_years(self, db):
        assert compute_stats(db).decades == [(1970, 2), (1990, 4), (2020, 1)]

    def test_viewings_and_runtime_per_month_use_the_watched_date(self, db):
        assert compute_stats(db).per_month == [("2026-07", 3, 518), ("2026-08", 4, 404)]

    def test_most_rewatched_is_per_user(self, db):
        stats = compute_stats(db)

        assert [(r.user, r.title, r.times) for r in stats.most_rewatched] == [("mario", "Heat", 2)]
        assert compute_stats(db, user="franco").most_rewatched == []


class TestGroupExtras:
    def test_users_ranked_by_viewings(self, db):
        extras = group_extras(db)

        assert [(u.name, u.viewings, u.runtime_minutes) for u in extras.users] == [
            ("mario", 4, 635),
            ("franco", 3, 287),
        ]

    def test_most_watched_films_with_distinct_viewers(self, db):
        extras = group_extras(db)

        assert [(f.title, f.views, f.viewers) for f in extras.most_watched] == [
            ("Heat", 3, 2),
            ("Alien", 2, 2),
            ("Casino", 1, 1),
            ("Sconosciuto", 1, 1),
        ]

    def test_films_seen_by_every_user(self, db):
        assert group_extras(db).seen_by_all == ["Alien", "Heat"]

    def test_a_single_user_group_has_no_shared_films(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        db.add_viewing(
            user_id=db.user_id_by_whatsapp("Mario Rossi"),
            tmdb_id=1,
            watched_on=date(2026, 7, 5),
            watched_on_source="body",
            rating=None,
            sent_at=datetime(2026, 7, 6),
            source_ref="r",
        )

        assert group_extras(db).seen_by_all == []


def _add(db, source_ref, user, tmdb_id, day):
    db.add_viewing(
        user_id=db.user_id_by_whatsapp(f"{user.capitalize()} Rossi"),
        tmdb_id=tmdb_id,
        watched_on=day,
        watched_on_source="body",
        rating=None,
        sent_at=datetime(2026, 12, 1),
        source_ref=source_ref,
    )


class TestRuntime:
    def test_average_longest_and_shortest_ignore_viewings_without_runtime(self, db):
        stats = compute_stats(db)

        assert stats.average_runtime_minutes == 154  # (3*170 + 178 + 2*117) / 6 = 153,67
        assert (stats.longest_film.title, stats.longest_film.minutes) == ("Casino", 178)
        assert (stats.shortest_film.title, stats.shortest_film.minutes) == ("Alien", 117)

    def test_user_runtime(self, db):
        stats = compute_stats(db, user="mario")

        assert stats.average_runtime_minutes == 159  # 635 / 4 = 158,75

    def test_no_runtime_data_means_no_runtime_stats(self):
        stats = compute_stats(Database.in_memory())

        assert (stats.average_runtime_minutes, stats.longest_film, stats.shortest_film) == (None, None, None)


class TestWeekdays:
    def test_counts_from_monday_to_sunday_by_watched_date(self, db):
        # 05/07 dom, 06/07 lun, 10/07 ven, 01/08 sab, 15/08 sab, 16/08 dom, 20/08 gio
        assert compute_stats(db).weekdays == [1, 0, 0, 1, 1, 2, 2]

    def test_user_weekdays(self, db):
        assert compute_stats(db, user="franco").weekdays == [1, 0, 0, 1, 0, 0, 1]


class TestStreaks:
    def test_longest_run_of_consecutive_days_even_across_a_month_end(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        for index, day in enumerate([date(2026, 7, 31), date(2026, 8, 1), date(2026, 8, 2), date(2026, 8, 10), date(2026, 8, 11)]):
            _add(db, f"r{index}", "mario", 1, day)

        assert compute_stats(db).longest_streak == Streak(3, "2026-07-31", "2026-08-02")

    def test_several_viewings_on_the_same_day_count_once(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        for index in range(3):
            _add(db, f"r{index}", "mario", 1, date(2026, 8, 1))

        assert compute_stats(db).longest_streak == Streak(1, "2026-08-01", "2026-08-01")

    def test_group_streak_counts_any_user_and_ties_go_to_the_earliest(self, db):
        assert compute_stats(db).longest_streak == Streak(2, "2026-07-05", "2026-07-06")

    def test_user_streak_only_counts_their_own_days(self, db):
        assert compute_stats(db, user="mario").longest_streak == Streak(1, "2026-07-05", "2026-07-05")

    def test_no_viewings_means_no_streak(self):
        assert compute_stats(Database.in_memory()).longest_streak is None


class TestBusiestDays:
    def test_days_with_most_viewings_across_users(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None), UserConfig("franco", "Franco Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        db.save_movie(movie(2, "Casino", 1995, 178))
        _add(db, "a", "mario", 1, date(2026, 8, 1))
        _add(db, "b", "mario", 2, date(2026, 8, 1))
        _add(db, "c", "franco", 1, date(2026, 8, 1))
        _add(db, "d", "franco", 2, date(2026, 8, 5))
        _add(db, "e", "mario", 2, date(2026, 7, 1))

        assert compute_stats(db).busiest_days == [("2026-08-01", 3), ("2026-07-01", 1), ("2026-08-05", 1)]
        assert compute_stats(db, user="franco").busiest_days == [("2026-08-01", 1), ("2026-08-05", 1)]
        assert compute_stats(db, top_n=1).busiest_days == [("2026-08-01", 3)]


class TestRecords:
    @staticmethod
    def seeded():
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None), UserConfig("franco", "Franco Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        # luglio 2026: lunedì 6 (2 film), martedì 7, domenica 12 (stessa settimana: 4), lunedì 13 (settimana dopo)
        for ref, user, day in [
            ("a", "mario", date(2026, 7, 6)),
            ("b", "mario", date(2026, 7, 6)),
            ("c", "franco", date(2026, 7, 7)),
            ("d", "mario", date(2026, 7, 12)),
            ("e", "mario", date(2026, 7, 13)),
            ("f", "mario", date(2026, 8, 1)),
            ("g", "mario", date(2027, 1, 1)),
        ]:
            _add(db, ref, user, 1, day)
        return db

    def test_the_most_films_in_a_day_week_month_and_year(self):
        records = compute_stats(self.seeded()).records

        assert records == [
            Record("giorno", 2, "2026-07-06", "2026-07-06"),
            Record("settimana", 4, "2026-07-06", "2026-07-12"),
            Record("mese", 5, "2026-07-01", "2026-07-31"),
            Record("anno", 6, "2026-01-01", "2026-12-31"),
        ]

    def test_weeks_run_from_monday_to_sunday_and_cross_months(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        for ref, day in [("a", date(2026, 7, 30)), ("b", date(2026, 7, 31)), ("c", date(2026, 8, 2))]:
            _add(db, ref, "mario", 1, day)

        week = next(r for r in compute_stats(db).records if r.period == "settimana")

        assert week == Record("settimana", 3, "2026-07-27", "2026-08-02")

    def test_ties_go_to_the_earliest_period(self):
        db = Database.in_memory()
        db.sync_users([UserConfig("mario", "Mario Rossi", None)])
        db.save_movie(movie(1, "Heat", 1995, 170))
        _add(db, "a", "mario", 1, date(2026, 8, 5))
        _add(db, "b", "mario", 1, date(2026, 7, 5))

        assert compute_stats(db).records[0] == Record("giorno", 1, "2026-07-05", "2026-07-05")

    def test_records_follow_the_user_and_the_period_filters(self):
        db = self.seeded()

        franco = compute_stats(db, user="franco").records
        later = compute_stats(db, since=date(2026, 7, 13)).records

        assert franco[0] == Record("giorno", 1, "2026-07-07", "2026-07-07")
        assert later[1] == Record("settimana", 1, "2026-07-13", "2026-07-19")

    def test_no_viewings_no_records(self):
        assert compute_stats(Database.in_memory()).records == []


class TestPeriod:
    def test_since_and_until_are_inclusive(self, db):
        assert compute_stats(db, since=date(2026, 8, 15), until=date(2026, 8, 16)).viewings == 2

    def test_only_since(self, db):
        assert compute_stats(db, since=date(2026, 8, 1)).viewings == 4

    def test_only_until(self, db):
        assert compute_stats(db, until=date(2026, 7, 31)).viewings == 3

    def test_period_applies_to_every_breakdown(self, db):
        stats = compute_stats(db, since=date(2026, 8, 1))

        assert stats.per_month == [("2026-08", 4, 404)]
        assert stats.top_directors[0] == ("Ridley Scott", 2)
        assert stats.longest_streak == Streak(2, "2026-08-15", "2026-08-16")

    def test_period_combines_with_user(self, db):
        assert compute_stats(db, user="mario", since=date(2026, 8, 1)).viewings == 2

    def test_period_applies_to_group_extras(self, db):
        extras = group_extras(db, since=date(2026, 8, 1))

        assert [(u.name, u.viewings, u.runtime_minutes) for u in extras.users] == [
            ("franco", 2, 117),
            ("mario", 2, 287),
        ]

    def test_empty_period_gives_empty_stats(self, db):
        stats = compute_stats(db, since=date(2030, 1, 1))

        assert (stats.viewings, stats.longest_streak, stats.weekdays) == (0, None, [0] * 7)


def series(tmdb_id, title, year, genres=(), creators=()):
    return SeriesDetails(tmdb_id, title, title, year, tuple(genres), tuple(creators))


@pytest.fixture
def series_db():
    db = Database.in_memory()
    db.sync_users([UserConfig("mario", "Mario Rossi", None), UserConfig("franco", "Franco Rossi", None)])
    db.save_series(series(1, "Breaking Bad", 2008, [(18, "Drammatico"), (80, "Crime")], [(66633, "Vince Gilligan")]))
    db.save_series(series(2, "The Wire", 2002, [(80, "Crime"), (18, "Drammatico")], [(1, "David Simon")]))
    e1 = db.save_episode(1, 2, 5, 47)   # Breaking Bad S02E05
    e2 = db.save_episode(1, 2, 6, 48)   # Breaking Bad S02E06
    e3 = db.save_episode(2, 1, 1, 60)   # The Wire S01E01
    e4 = db.save_episode(2, 1, 2, None)  # The Wire S01E02, senza durata
    views = [
        ("mario", e1, date(2026, 7, 5), 4.5),
        ("mario", e1, date(2026, 8, 1), 5.0),  # mario rivisto e1
        ("mario", e2, date(2026, 7, 10), None),
        ("franco", e1, date(2026, 7, 6), 4.0),
        ("franco", e3, date(2026, 8, 16), None),
        ("franco", e4, date(2026, 8, 20), None),
    ]
    for index, (user, episode_id, watched_on, rating) in enumerate(views):
        db.add_episode_viewing(
            user_id=db.user_id_by_whatsapp(f"{user.capitalize()} Rossi"),
            episode_id=episode_id,
            watched_on=watched_on,
            watched_on_source="body",
            rating=rating,
            sent_at=datetime(2026, 9, 1),
            source_ref=f"e{index}",
        )
    return db


class TestSeriesTotals:
    def test_group_totals(self, series_db):
        stats = compute_series_stats(series_db)

        assert stats.episodes == 6
        assert stats.distinct_episodes == 4
        assert stats.distinct_series == 2
        assert stats.rewatches == 1  # mario ha rivisto e1; franco che vede e1 non è una rivisione
        assert stats.runtime_minutes == 47 + 47 + 48 + 47 + 60
        assert stats.viewings_without_runtime == 1

    def test_user_totals(self, series_db):
        stats = compute_series_stats(series_db, user="mario")

        assert (stats.episodes, stats.distinct_episodes, stats.distinct_series, stats.rewatches) == (3, 2, 1, 1)
        assert stats.runtime_minutes == 142
        assert stats.viewings_without_runtime == 0

    def test_average_rating_counts_only_rated_episodes(self, series_db):
        group = compute_series_stats(series_db)

        assert (group.rated_viewings, group.average_rating) == (3, pytest.approx(13.5 / 3))

    def test_no_episodes_means_no_stats(self):
        stats = compute_series_stats(Database.in_memory())

        assert (stats.episodes, stats.average_rating, stats.runtime_minutes) == (0, None, 0)

    def test_unknown_user_is_rejected(self, series_db):
        with pytest.raises(UnknownUser, match="nessuno"):
            compute_series_stats(series_db, user="nessuno")

    def test_deleted_episodes_are_not_counted(self, series_db):
        series_db._conn.execute("UPDATE episode_viewing SET deleted_at = '2026-09-01' WHERE source_ref = 'e0'")

        assert compute_series_stats(series_db, user="mario").episodes == 2


class TestSeriesBreakdowns:
    def test_top_genres_and_creators(self, series_db):
        stats = compute_series_stats(series_db)

        assert stats.top_genres == [("Crime", 6), ("Drammatico", 6)]
        assert stats.top_creators == [("Vince Gilligan", 4), ("David Simon", 2)]

    def test_decades_and_per_month(self, series_db):
        stats = compute_series_stats(series_db)

        assert stats.decades == [(2000, 6)]
        assert stats.per_month == [("2026-07", 3, 142), ("2026-08", 3, 107)]

    def test_streak_and_records_follow_the_same_rules(self, series_db):
        stats = compute_series_stats(series_db)

        assert stats.longest_streak == Streak(2, "2026-07-05", "2026-07-06")
        assert stats.records[0] == Record("giorno", 1, "2026-07-05", "2026-07-05")


class TestSeriesGroupExtras:
    def test_users_ranked_by_episodes_with_ties_by_name(self, series_db):
        extras = series_group_extras(series_db)

        assert [(u.name, u.episodes, u.runtime_minutes) for u in extras.users] == [
            ("franco", 3, 107),
            ("mario", 3, 142),
        ]

    def test_most_watched_series_with_distinct_viewers(self, series_db):
        extras = series_group_extras(series_db)

        assert [(s.title, s.episodes, s.viewers) for s in extras.most_watched] == [
            ("Breaking Bad", 4, 2),
            ("The Wire", 2, 1),
        ]

    def test_series_seen_by_every_user(self, series_db):
        assert series_group_extras(series_db).seen_by_all == ["Breaking Bad"]
