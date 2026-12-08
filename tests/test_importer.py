from datetime import date, datetime

import pytest

from watchlog.config import Corrections, SeriesCorrections, UserConfig, load_corrections
from watchlog.db import Database
from watchlog.importer import (
    apply_import,
    corrections_template,
    import_chat,
    plan_import,
    render_import_report,
)
from watchlog.resolver import resolve
from watchlog.tmdb import Candidate, EpisodeDetails, MovieDetails, SeriesDetails, TmdbError

USERS = [UserConfig("mario", "Mario Rossi", None), UserConfig("franco", "Franco Rossi", "111")]

CHAT = (
    "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
    "06/07/26, 00:46 - Franco Rossi: 04/07/2026 - Heat (1995) [4.5]\n"
    "06/07/26, 00:47 - Giuseppe Verdi: 05/07/2026 - Heat (1995)\n"
)


def candidate(tmdb_id, year, title):
    return Candidate(tmdb_id, None, title, title, year, 1.0)


def details(tmdb_id, title, year):
    return MovieDetails(tmdb_id, title, title, year, 120, ((18, "Drammatico"),), ((1, "Regista"),))


class FakeClient:
    def __init__(self, found, info):
        self.found = found  # titolo -> [Candidate]
        self.info = info  # tmdb_id -> MovieDetails
        self.search_calls = []
        self.details_calls = []

    def search(self, title):
        self.search_calls.append(title)
        return self.found.get(title, [])

    def details(self, tmdb_id):
        self.details_calls.append(tmdb_id)
        return self.info[tmdb_id]


def make(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users(USERS)
    client = FakeClient({"Heat": [candidate(949, 1995, "Heat")]}, {949: details(949, "Heat", 1995)})
    return db, client


def test_mapped_users_get_their_viewings_with_the_body_date_and_rating(tmp_path):
    db, client = make(tmp_path)

    report = import_chat(CHAT, db, client, Corrections({}))

    rows = sorted((v["user"], str(v["watched_on"]), v["rating"]) for v in db.list_viewings())
    assert rows == [("franco", "2026-07-04", 4.5), ("mario", "2026-07-05", None)]
    assert report.entries == 3
    assert report.inserted == 2


def test_unmapped_author_is_skipped_and_counted(tmp_path):
    db, client = make(tmp_path)

    report = import_chat(CHAT, db, client, Corrections({}))

    assert report.unmapped_authors == {"Giuseppe Verdi": 1}


def test_importing_twice_adds_nothing_and_does_not_call_tmdb_again(tmp_path):
    db, client = make(tmp_path)
    import_chat(CHAT, db, client, Corrections({}))
    searches, fetched = len(client.search_calls), len(client.details_calls)

    report = import_chat(CHAT, db, client, Corrections({}))

    assert report.inserted == 0
    assert report.duplicates == 2
    assert len(db.list_viewings()) == 2
    assert (len(client.search_calls), len(client.details_calls)) == (searches, fetched)


def test_movie_details_are_fetched_once_per_film_not_per_viewing(tmp_path):
    db, client = make(tmp_path)

    report = import_chat(CHAT, db, client, Corrections({}))

    assert client.details_calls == [949]
    assert client.search_calls == ["Heat"]
    assert report.new_movies == 1


def test_movie_already_in_the_database_is_not_fetched_again(tmp_path):
    db, client = make(tmp_path)
    db.save_movie(details(949, "Heat", 1995))

    report = import_chat(CHAT, db, client, Corrections({}))

    assert client.details_calls == []
    assert report.new_movies == 0
    assert report.inserted == 2


def test_ambiguous_film_is_reported_and_not_imported(tmp_path):
    db, _ = make(tmp_path)
    client = FakeClient({"Heat": [candidate(1, 1995, "Heat"), candidate(2, 1995, "Heat")]}, {})

    report = import_chat(CHAT, db, client, Corrections({}))

    assert report.inserted == 0
    assert [(r.title, r.year, r.status) for r in report.unresolved] == [("Heat", 1995, "ambiguous")]
    assert report.unresolved_viewings == 2


def test_not_found_film_is_reported(tmp_path):
    db, _ = make(tmp_path)

    report = import_chat(CHAT, db, FakeClient({}, {}), Corrections({}))

    assert [r.status for r in report.unresolved] == ["not_found"]


def test_correction_resolves_an_otherwise_ambiguous_film(tmp_path):
    db, _ = make(tmp_path)
    client = FakeClient(
        {"Heat": [candidate(1, 1995, "Heat"), candidate(2, 1995, "Heat")]},
        {2: details(2, "Heat", 1995)},
    )

    report = import_chat(CHAT, db, client, Corrections({("heat", 1995): 2}))

    assert report.inserted == 2
    assert report.unresolved == []
    assert client.search_calls == []
    assert client.details_calls == [2]


def test_parser_anomalies_are_carried_into_the_report(tmp_path):
    db, client = make(tmp_path)
    chat = CHAT + "06/07/26, 00:48 - Mario Rossi: ciao a tutti\n"

    report = import_chat(chat, db, client, Corrections({}))

    assert [a.raw for a in report.anomalies] == ["ciao a tutti"]


class TestCorrectionsTemplate:
    def test_single_candidate_becomes_an_active_line_with_its_id(self):
        sesto = resolve("Il Sesto Senso", 1999, [Candidate(745, "The Sixth Sense - Il sesto senso", None, None, 1999, 1.0)])

        template = corrections_template([sesto])

        assert '  - {title: "Il Sesto Senso", year: 1999, tmdb_id: 745}' in template
        assert "The Sixth Sense - Il sesto senso (1999)" in template

    def test_several_candidates_are_listed_in_a_commented_line_to_choose_from(self):
        reunion = resolve("Reunion", 2024, [candidate(1, 2024, "Reunion"), candidate(2, 2024, "Reunion")])

        template = corrections_template([reunion])

        assert '  # - {title: "Reunion", year: 2024, tmdb_id: ???}' in template
        assert "1 Reunion (2024) | 2 Reunion (2024)" in template

    def test_not_found_is_a_commented_placeholder(self):
        lost = resolve("In the Lost Landa", 2025, [])

        template = corrections_template([lost])

        assert '  # - {title: "In the Lost Landa", year: 2025, tmdb_id: ???}' in template
        assert "non trovato" in template

    def test_nothing_unresolved_gives_an_empty_template(self):
        assert corrections_template([]) == ""

    def test_template_is_a_valid_corrections_file_with_only_the_active_lines(self, tmp_path):
        resolutions = [
            resolve("Il Sesto Senso", 1999, [Candidate(745, "The Sixth Sense - Il sesto senso", None, None, 1999, 1.0)]),
            resolve("Reunion", 2024, [candidate(1, 2024, "Reunion"), candidate(2, 2024, "Reunion")]),
            resolve('Dice "ciao"', 2020, []),
        ]
        path = tmp_path / "corrections.yaml"
        path.write_text(corrections_template(resolutions), encoding="utf-8")

        corrections = load_corrections(path)

        assert corrections.get("Il Sesto Senso", 1999) == 745
        assert corrections.get("Reunion", 2024) is None
        assert corrections.get('Dice "ciao"', 2020) is None

    def test_titles_with_quotes_survive_when_the_line_is_activated(self, tmp_path):
        template = corrections_template([resolve('Dice "ciao"', 2020, [])])
        path = tmp_path / "corrections.yaml"
        path.write_text(template.replace("# - ", "- ").replace("???", "99"), encoding="utf-8")

        assert load_corrections(path).get('Dice "ciao"', 2020) == 99


class TestSuspiciousDates:
    def run(self, tmp_path, lines):
        db, client = make(tmp_path)
        return import_chat("\n".join(lines) + "\n", db, client, Corrections({})), db, client

    def test_body_date_far_before_the_sent_date_is_flagged(self, tmp_path):
        report, _, _ = self.run(tmp_path, ["06/07/26, 00:45 - Mario Rossi: 05/01/2025 - Heat (1995)"])

        assert [(e.line_no, e.author, str(e.watched_on)) for e in report.suspicious_dates] == [
            (1, "Mario Rossi", "2025-01-05")
        ]
        assert report.inserted == 1  # l'avviso non blocca l'import

    def test_body_date_after_the_sent_date_is_flagged(self, tmp_path):
        report, _, _ = self.run(tmp_path, ["06/07/26, 00:45 - Mario Rossi: 07/07/2026 - Heat (1995)"])

        assert len(report.suspicious_dates) == 1

    def test_usual_delays_are_not_flagged(self, tmp_path):
        report, _, _ = self.run(
            tmp_path,
            [
                "06/07/26, 00:45 - Mario Rossi: 06/07/2026 - Heat (1995)",
                "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Heat (1995)",
            ],
        )

        assert report.suspicious_dates == []

    def test_limit_is_31_days_included(self, tmp_path):
        ok, _, _ = self.run(tmp_path, ["06/08/26, 10:00 - Mario Rossi: 06/07/2026 - Heat (1995)"])
        flagged, _, _ = self.run(tmp_path, ["06/08/26, 10:00 - Mario Rossi: 05/07/2026 - Heat (1995)"])

        assert ok.suspicious_dates == []
        assert len(flagged.suspicious_dates) == 1

    def test_missing_body_date_is_never_flagged(self, tmp_path):
        report, _, _ = self.run(tmp_path, ["06/07/26, 00:45 - Mario Rossi: Heat (1995)"])

        assert report.suspicious_dates == []

    def test_already_imported_lines_are_still_checked(self, tmp_path):
        line = ["06/07/26, 00:45 - Mario Rossi: 05/01/2025 - Heat (1995)"]
        _, db, client = self.run(tmp_path, line)

        again = import_chat(line[0] + "\n", db, client, Corrections({}))

        assert again.duplicates == 1
        assert len(again.suspicious_dates) == 1


class TestSameMessagesFromAnotherExport:
    ANDROID = (
        "06/07/26, 14:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
        "18/12/25, 12:24 - Franco Rossi: 17/12/2025 - Heat (1995)\n"
    )
    US_TWELVE_HOUR = (
        "[07/06/26, 2:45:32 PM] Tu: 05/07/2026 - Heat (1995)\n"
        "[12/18/25, 12:24:38 PM] Franco Rossi: 17/12/2025 - Heat (1995)\n"
    )

    def test_a_later_export_in_another_format_does_not_duplicate_what_is_already_there(self, tmp_path):
        db = Database.open(tmp_path / "w.sqlite")
        db.sync_users([UserConfig("mario", "Mario Rossi", None, ("Tu",)), UserConfig("franco", "Franco Rossi", None)])
        client = FakeClient({"Heat": [candidate(949, 1995, "Heat")]}, {949: details(949, "Heat", 1995)})
        first = import_chat(self.ANDROID, db, client, Corrections({}))

        second = import_chat(self.US_TWELVE_HOUR, db, client, Corrections({}))

        assert first.inserted == 2
        assert (second.inserted, second.duplicates, second.unmapped_authors) == (0, 2, {})
        assert len(db.list_viewings()) == 2

    def test_seconds_do_not_make_a_message_look_new(self, tmp_path):
        db, client = make(tmp_path)
        import_chat("06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n", db, client, Corrections({}))

        again = import_chat("[06/07/26, 00:45:59] Mario Rossi: 05/07/2026 - Heat (1995)\n", db, client, Corrections({}))

        assert (again.inserted, again.duplicates) == (0, 1)

    def test_an_alias_is_reported_as_unmapped_only_when_it_is_not_configured(self, tmp_path):
        db, client = make(tmp_path)

        report = import_chat("[12/18/25, 12:24:38 PM] Tu: 17/12/2025 - Heat (1995)\n", db, client, Corrections({}))

        assert report.unmapped_authors == {"Tu": 1}


class TestProbableDuplicates:
    """Lo stesso utente, lo stesso film e lo stesso giorno di una visione già registrata: quasi sempre un messaggio
    modificato e riesportato, o una visione scritta anche su un'altra fonte."""

    EDITED_ONCE = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
    EDITED_TWICE = "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Heat (1995)\n"  # stesso film e giorno, un minuto dopo

    def test_an_edited_message_is_reported_and_not_inserted_again(self, tmp_path):
        db, client = make(tmp_path)
        import_chat(self.EDITED_ONCE, db, client, Corrections({}))

        report = import_chat(self.EDITED_TWICE, db, client, Corrections({}))

        assert (report.inserted, report.duplicates) == (0, 0)
        assert [(e.line_no, e.author, e.title) for e in report.probable_duplicates] == [(1, "Mario Rossi", "Heat")]
        assert len(db.list_viewings()) == 1

    def test_another_day_or_another_user_is_a_new_viewing(self, tmp_path):
        db, client = make(tmp_path)
        import_chat(self.EDITED_ONCE, db, client, Corrections({}))
        chat = (
            "06/07/26, 00:50 - Mario Rossi: 06/07/2026 - Heat (1995)\n"
            "06/07/26, 00:51 - Franco Rossi: 05/07/2026 - Heat (1995)\n"
        )

        report = import_chat(chat, db, client, Corrections({}))

        assert (report.inserted, report.probable_duplicates) == (2, [])

    def test_a_viewing_already_recorded_by_the_bot_counts_too(self, tmp_path):
        db, client = make(tmp_path)
        user_id = db.user_id_by_whatsapp("Mario Rossi")
        db.save_movie(details(949, "Heat", 1995))
        db.add_viewing(
            user_id=user_id,
            tmdb_id=949,
            watched_on=date(2026, 7, 5),
            watched_on_source="body",
            rating=None,
            sent_at=datetime(2026, 7, 6, 10, 0),
            source_ref="discord:1",
        )
        db.commit()

        report = import_chat(self.EDITED_ONCE, db, client, Corrections({}))

        assert report.inserted == 0 and len(report.probable_duplicates) == 1

    def test_two_lines_of_the_same_file_for_the_same_day_keep_the_first_and_report_the_second(self, tmp_path):
        db, client = make(tmp_path)

        report = import_chat(self.EDITED_ONCE + self.EDITED_TWICE, db, client, Corrections({}))

        assert (report.inserted, len(report.probable_duplicates)) == (1, 1)

    def test_cancelled_viewings_do_not_block_a_new_one(self, tmp_path):
        db, client = make(tmp_path)
        import_chat(self.EDITED_ONCE, db, client, Corrections({}))
        db.cancel_viewing(1)
        db.commit()

        report = import_chat(self.EDITED_TWICE, db, client, Corrections({}))

        assert (report.inserted, report.probable_duplicates) == (1, [])


class TestPlanAndApply:
    """Il piano non scrive: le chiamate TMDB restano fuori dalla transazione, che dura solo l'apply."""

    def test_planning_does_not_write(self, tmp_path):
        db, client = make(tmp_path)

        plan = plan_import(CHAT, db, client, Corrections({}))

        assert plan.report.inserted == 2
        assert len(plan.viewings) == 2
        assert db.list_viewings() == []
        assert db.query("SELECT COUNT(*) AS count FROM movie")[0]["count"] == 0

    def test_applying_the_plan_writes_movies_and_viewings(self, tmp_path):
        db, client = make(tmp_path)

        report = apply_import(db, plan_import(CHAT, db, client, Corrections({})))

        assert report.inserted == 2
        assert sorted(v["user"] for v in db.list_viewings()) == ["franco", "mario"]
        assert db.has_movie(949) is True

    def test_applying_the_same_plan_twice_does_not_duplicate(self, tmp_path):
        db, client = make(tmp_path)
        plan = plan_import(CHAT, db, client, Corrections({}))
        apply_import(db, plan)

        report = apply_import(db, plan)

        assert (report.inserted, report.duplicates) == (0, 2)
        assert len(db.list_viewings()) == 2

    def test_planning_keeps_the_first_of_two_same_day_lines(self, tmp_path):
        db, client = make(tmp_path)
        chat = (
            "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
            "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
        )

        plan = plan_import(chat, db, client, Corrections({}))

        assert (plan.report.inserted, len(plan.report.probable_duplicates)) == (1, 1)
        assert len(plan.viewings) == 1

    def test_planning_sees_identical_messages_in_the_same_minute(self, tmp_path):
        db, client = make(tmp_path)
        line = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"

        plan = plan_import(line * 2, db, client, Corrections({}))

        assert (plan.report.inserted, plan.report.duplicates) == (1, 1)
        assert len(plan.viewings) == 1

    def test_planning_fetches_details_once_for_the_same_new_film(self, tmp_path):
        db, client = make(tmp_path)

        plan = plan_import(CHAT, db, client, Corrections({}))

        assert client.details_calls == [949]
        assert plan.report.new_movies == 1
        assert [movie.tmdb_id for movie in plan.movies.values()] == [949]

    def test_a_tmdb_error_while_planning_leaves_the_database_untouched(self, tmp_path):
        db, _ = make(tmp_path)

        class BrokenClient:
            def search(self, title):
                return [candidate(949, 1995, "Heat")]

            def details(self, tmdb_id):
                raise TmdbError("TMDB non raggiungibile")

        with pytest.raises(TmdbError):
            plan_import(CHAT, db, BrokenClient(), Corrections({}))

        assert db.list_viewings() == []
        assert db.query("SELECT COUNT(*) AS count FROM movie")[0]["count"] == 0

    def test_report_text_marks_the_dry_run_and_lists_the_sections(self, tmp_path):
        db, client = make(tmp_path)

        text = render_import_report(plan_import(CHAT, db, client, Corrections({})).report, dry_run=True)

        assert text.startswith("Import (dry-run: nessuna scrittura)")
        assert "visualizzazioni nel file: 3" in text
        assert "inseriti: 2" in text
        assert "Utenti non mappati" in text
        assert "Giuseppe Verdi: 1" in text


SERIES_CHAT = (
    "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
    "06/07/26, 00:46 - Franco Rossi: 04/07/2026 - Breaking Bad (2008) S02E05 [4.5]\n"
    "06/07/26, 00:47 - Giuseppe Verdi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
)


def series(tmdb_id, title, year):
    return SeriesDetails(tmdb_id, title, title, year, ((18, "Drammatico"),), ((1, "Creatore"),))


class SeriesClient:
    def __init__(self, found, info, episodes):
        self.found = found  # titolo -> [Candidate]
        self.info = info  # tmdb_id -> SeriesDetails
        self.episodes = episodes  # (tmdb_id, stagione) -> {numero episodio: durata}
        self.search_tv_calls = []
        self.series_details_calls = []
        self.season_calls = []

    def search_tv(self, title):
        self.search_tv_calls.append(title)
        return self.found.get(title, [])

    def series_details(self, tmdb_id):
        self.series_details_calls.append(tmdb_id)
        return self.info[tmdb_id]

    def season_episodes(self, tmdb_id, season_number):
        self.season_calls.append((tmdb_id, season_number))
        return [EpisodeDetails(n, runtime) for n, runtime in sorted(self.episodes.get((tmdb_id, season_number), {}).items())]


def make_series(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users(USERS)
    client = SeriesClient(
        {"Breaking Bad": [candidate(1396, 2008, "Breaking Bad")]},
        {1396: series(1396, "Breaking Bad", 2008)},
        {(1396, 2): {5: 47}},
    )
    return db, client


class TestSeriesImport:
    def test_episodes_are_imported_with_season_episode_and_rating(self, tmp_path):
        db, client = make_series(tmp_path)

        report = import_chat(SERIES_CHAT, db, client, Corrections({}))

        rows = sorted(
            (v["user"], str(v["watched_on"]), v["rating"], v["season_number"], v["episode_number"])
            for v in db.list_episode_viewings()
        )
        assert rows == [("franco", "2026-07-04", 4.5, 2, 5), ("mario", "2026-07-05", None, 2, 5)]
        assert (report.entries, report.inserted, report.new_series) == (3, 2, 1)
        assert db.list_viewings() == []

    def test_series_details_and_season_are_fetched_once(self, tmp_path):
        db, client = make_series(tmp_path)

        import_chat(SERIES_CHAT, db, client, Corrections({}))

        assert client.series_details_calls == [1396]
        assert client.season_calls == [(1396, 2)]
        assert client.search_tv_calls == ["Breaking Bad"]

    def test_importing_series_twice_adds_nothing_and_does_not_call_tmdb_again(self, tmp_path):
        db, client = make_series(tmp_path)
        import_chat(SERIES_CHAT, db, client, Corrections({}))
        searches = len(client.search_tv_calls)

        report = import_chat(SERIES_CHAT, db, client, Corrections({}))

        assert report.inserted == 0
        assert report.duplicates == 2
        assert len(db.list_episode_viewings()) == 2
        assert len(client.search_tv_calls) == searches

    def test_two_episodes_of_the_same_series_on_the_same_day_are_distinct(self, tmp_path):
        db, client = make_series(tmp_path)
        client.episodes[(1396, 2)] = {5: 47, 6: 48}
        chat = (
            "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
            "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E06\n"
        )

        report = import_chat(chat, db, client, Corrections({}))

        assert report.inserted == 2
        assert len(db.list_episode_viewings()) == 2

    def test_same_episode_on_the_same_day_is_a_probable_duplicate(self, tmp_path):
        db, client = make_series(tmp_path)
        chat = (
            "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
            "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
        )

        report = import_chat(chat, db, client, Corrections({}))

        assert (report.inserted, len(report.probable_duplicates)) == (1, 1)
        assert len(db.list_episode_viewings()) == 1

    def test_episode_not_in_the_season_is_reported(self, tmp_path):
        db, client = make_series(tmp_path)
        chat = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E99\n"

        report = import_chat(chat, db, client, Corrections({}))

        assert report.inserted == 0
        assert [(e.line_no, e.season, e.episode) for e in report.missing_episodes] == [(1, 2, 99)]

    def test_ambiguous_series_is_reported_and_not_imported(self, tmp_path):
        db = Database.open(tmp_path / "w.sqlite")
        db.sync_users(USERS)
        client = SeriesClient({"Fargo": [candidate(1, 2014, "Fargo"), candidate(2, 2014, "Fargo")]}, {}, {})
        chat = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Fargo (2014) S01E01\n"

        report = import_chat(chat, db, client, Corrections({}))

        assert report.inserted == 0
        assert [(r.title, r.status) for r in report.unresolved_series] == [("Fargo", "ambiguous")]
        assert report.unresolved_series_viewings == 1

    def test_series_correction_resolves_an_otherwise_ambiguous_series(self, tmp_path):
        db = Database.open(tmp_path / "w.sqlite")
        db.sync_users(USERS)
        client = SeriesClient(
            {"Fargo": [candidate(1, 2014, "Fargo"), candidate(2, 2014, "Fargo")]},
            {2: series(2, "Fargo", 2014)},
            {(2, 1): {1: 68}},
        )
        chat = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Fargo (2014) S01E01\n"

        report = import_chat(chat, db, client, Corrections({}), SeriesCorrections({("fargo", 2014): 2}))

        assert report.inserted == 1
        assert report.unresolved_series == []
        assert client.search_tv_calls == []
        assert client.series_details_calls == [2]


class TestImportTipo:
    def test_tipo_serie_flags_a_film_line_as_wrong_type(self, tmp_path):
        db, client = make_series(tmp_path)
        chat = SERIES_CHAT + "06/07/26, 00:48 - Mario Rossi: 05/07/2026 - Heat (1995)\n"

        report = import_chat(chat, db, client, Corrections({}), tipo="serie")

        assert report.inserted == 2
        assert [(e.line_no, e.title) for e in report.wrong_type] == [(4, "Heat")]
        assert db.list_viewings() == []

    def test_tipo_film_flags_an_episode_line_as_wrong_type(self, tmp_path):
        db, client = make(tmp_path)
        chat = (
            "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
            "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
        )

        report = import_chat(chat, db, client, Corrections({}), tipo="film")

        assert report.inserted == 1
        assert [(e.line_no, e.title) for e in report.wrong_type] == [(2, "Breaking Bad")]
        assert db.list_episode_viewings() == []

    def test_tipo_tutto_imports_both(self, tmp_path):
        db = Database.open(tmp_path / "w.sqlite")
        db.sync_users(USERS)

        class CombinedClient(SeriesClient):
            def search(self, title):
                return [candidate(949, 1995, "Heat")] if title == "Heat" else []

            def details(self, tmdb_id):
                return details(tmdb_id, "Heat", 1995)

        client = CombinedClient(
            {"Breaking Bad": [candidate(1396, 2008, "Breaking Bad")]},
            {1396: series(1396, "Breaking Bad", 2008)},
            {(1396, 2): {5: 47}},
        )
        chat = (
            "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Heat (1995)\n"
            "06/07/26, 00:46 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"
        )

        report = import_chat(chat, db, client, Corrections({}))

        assert report.inserted == 2
        assert report.wrong_type == []
        assert len(db.list_viewings()) == 1
        assert len(db.list_episode_viewings()) == 1

    def test_unknown_tipo_is_rejected(self, tmp_path):
        db, client = make(tmp_path)

        with pytest.raises(ValueError, match="tipo"):
            import_chat("", db, client, Corrections({}), tipo="boh")


class TestSeriesReport:
    def test_series_unresolved_uses_the_series_corrections_section(self, tmp_path):
        db, client = make_series(tmp_path)
        client.found["Breaking Bad"] = [candidate(1, 2008, "Breaking Bad"), candidate(2, 2008, "Breaking Bad")]

        text = render_import_report(import_chat(SERIES_CHAT, db, client, Corrections({})), dry_run=False)

        assert "Serie da risolvere" in text
        assert "series_corrections:" in text

    def test_episode_with_a_marker_in_the_report(self, tmp_path):
        db, client = make_series(tmp_path)
        chat = "06/07/26, 00:45 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E99\n"

        text = render_import_report(import_chat(chat, db, client, Corrections({})), dry_run=False)

        assert "Episodi non trovati su TMDB" in text
        assert "Breaking Bad (2008) S02E99" in text
