from datetime import date, datetime
import threading

from watchlog.config import UserConfig
from watchlog.db import Database
from watchlog.tmdb import MovieDetails, SeriesDetails

MARIO = UserConfig("mario", "Mario Rossi", None)


def heat(**overrides):
    fields = dict(
        tmdb_id=949,
        title="Heat - La sfida",
        original_title="Heat",
        year=1995,
        runtime_minutes=170,
        genres=((28, "Azione"), (80, "Crime")),
        directors=((488, "Michael Mann"),),
    )
    return MovieDetails(**{**fields, **overrides})


def breaking_bad(**overrides):
    fields = dict(
        tmdb_id=1396,
        title="Breaking Bad",
        original_title="Breaking Bad",
        year=2008,
        genres=((18, "Dramma"), (80, "Crime")),
        creators=((66633, "Vince Gilligan"),),
    )
    return SeriesDetails(**{**fields, **overrides})


def add(db, user_id, source_ref="ref-1", **overrides):
    fields = dict(
        user_id=user_id,
        tmdb_id=949,
        watched_on=date(2026, 7, 5),
        watched_on_source="body",
        rating=None,
        sent_at=datetime(2026, 7, 6, 0, 45),
        source_ref=source_ref,
    )
    return db.add_viewing(**{**fields, **overrides})


def add_episode(db, user_id, source_ref="eref-1", **overrides):
    episode_id = db.save_episode(1396, 2, 5, 47)
    fields = dict(
        user_id=user_id,
        episode_id=episode_id,
        watched_on=date(2026, 7, 5),
        watched_on_source="body",
        rating=None,
        sent_at=datetime(2026, 7, 6, 0, 45),
        source_ref=source_ref,
    )
    return db.add_episode_viewing(**{**fields, **overrides})


def test_open_creates_file_and_parent_directory(tmp_path):
    path = tmp_path / "data" / "watchlog.sqlite"

    Database.open(path).close()

    assert path.is_file()


def test_data_survives_reopening(tmp_path):
    path = tmp_path / "w.sqlite"
    db = Database.open(path)
    db.sync_users([MARIO])
    db.save_movie(heat())
    add(db, db.user_id_by_whatsapp("Mario Rossi"))
    db.commit()
    db.close()

    reopened = Database.open(path)

    assert [v["title"] for v in reopened.list_viewings()] == ["Heat - La sfida"]


def test_sync_users_updates_discord_id_without_duplicating(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    first_id = db.user_id_by_whatsapp("Mario Rossi")

    db.sync_users([UserConfig("mario", "Mario Rossi", "555")])

    assert db.user_id_by_whatsapp("Mario Rossi") == first_id
    assert db.user_id_by_discord("555") == first_id


def test_unknown_names_have_no_user(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")

    assert db.user_id_by_whatsapp("Nessuno") is None


def test_viewing_with_same_source_ref_is_not_added_twice(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_movie(heat())
    user_id = db.user_id_by_whatsapp("Mario Rossi")

    assert add(db, user_id) is True
    assert add(db, user_id) is False
    assert len(db.list_viewings()) == 1
    assert db.has_viewing("ref-1") is True


def test_same_film_with_different_source_ref_is_a_rewatch(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_movie(heat())
    user_id = db.user_id_by_whatsapp("Mario Rossi")

    add(db, user_id, "ref-1")
    add(db, user_id, "ref-2", watched_on=date(2026, 8, 1))

    assert len(db.list_viewings()) == 2


def test_saving_a_movie_again_replaces_genres_and_directors(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")

    db.save_movie(heat())
    db.save_movie(heat(genres=((80, "Crime"),), directors=((1, "Altro"),)))

    assert db.movie_genres(949) == ["Crime"]
    assert db.movie_directors(949) == ["Altro"]
    assert db.has_movie(949) is True
    assert db.has_movie(1) is False


def test_in_memory_copy_does_not_touch_the_file(tmp_path):
    path = tmp_path / "w.sqlite"
    db = Database.open(path)
    db.sync_users([MARIO])
    db.commit()
    db.close()

    copy = Database.in_memory(copy_of=path)
    copy.save_movie(heat())
    add(copy, copy.user_id_by_whatsapp("Mario Rossi"))
    copy.commit()

    assert len(copy.list_viewings()) == 1
    assert Database.open(path).list_viewings() == []


def test_in_memory_without_source_starts_empty():
    assert Database.in_memory().list_viewings() == []


def test_sync_users_renames_an_existing_user_keeping_id_and_viewings(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_movie(heat())
    user_id = db.user_id_by_whatsapp("Mario Rossi")
    add(db, user_id)

    db.sync_users([UserConfig("Bastio", "Mario Rossi", "555")])

    assert db.user_id_by_whatsapp("Mario Rossi") == user_id
    assert db.user_id_by_discord("555") == user_id
    assert [v["user"] for v in db.list_viewings()] == ["Bastio"]
    assert db.query("SELECT COUNT(*) AS n FROM users")[0]["n"] == 1


def test_same_day_check_matches_user_film_and_date_and_ignores_deleted(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO, UserConfig("franco", "Franco Rossi", None)])
    db.save_movie(heat())
    mario, franco = db.user_id_by_whatsapp("Mario Rossi"), db.user_id_by_whatsapp("Franco Rossi")
    add(db, mario)

    assert db.has_viewing_same_day(mario, 949, date(2026, 7, 5)) is True
    assert db.has_viewing_same_day(mario, 949, date(2026, 7, 6)) is False
    assert db.has_viewing_same_day(mario, 1, date(2026, 7, 5)) is False
    assert db.has_viewing_same_day(franco, 949, date(2026, 7, 5)) is False

    db.query("UPDATE viewing SET deleted_at = '2026-08-01'")
    assert db.has_viewing_same_day(mario, 949, date(2026, 7, 5)) is False


def test_get_viewing_returns_the_joined_row_or_none(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_movie(heat())
    add(db, db.user_id_by_whatsapp("Mario Rossi"))

    viewing = db.get_viewing(1)

    assert (viewing["user"], viewing["title"], viewing["year"], viewing["watched_on"]) == (
        "mario",
        "Heat - La sfida",
        1995,
        "2026-07-05",
    )
    assert viewing["deleted_at"] is None
    assert db.get_viewing(99) is None


def test_cancel_viewing_marks_it_deleted_once(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_movie(heat())
    add(db, db.user_id_by_whatsapp("Mario Rossi"))

    assert db.cancel_viewing(1) is True
    assert db.cancel_viewing(1) is False
    assert db.cancel_viewing(99) is False
    assert db.get_viewing(1)["deleted_at"] is not None
    assert db.list_viewings() == []


def test_a_chat_name_is_found_by_canonical_name_or_alias(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", None, ("Tu",))])
    user_id = db.user_id_by_whatsapp("Mario Rossi")

    assert db.find_user_by_chat_name("Mario Rossi") == (user_id, "Mario Rossi")
    assert db.find_user_by_chat_name("Tu") == (user_id, "Mario Rossi")
    assert db.find_user_by_chat_name("Nessuno") is None


def test_aliases_follow_the_configuration_when_it_changes(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", None, ("Tu", "Mario"))])

    db.sync_users([UserConfig("mario", "Mario Rossi", None, ("Io",))])

    assert db.find_user_by_chat_name("Tu") is None
    assert db.find_user_by_chat_name("Mario") is None
    assert db.find_user_by_chat_name("Io") is not None


def test_set_rating_and_last_viewing_id(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", "1")])
    db.save_movie(MovieDetails(1, "Heat", "Heat", 1995, 170, (), ()))
    for index in (1, 2):
        db.add_viewing(
            user_id=1, tmdb_id=1, watched_on=date(2026, 7, index), watched_on_source="body",
            rating=None, sent_at=datetime(2026, 7, 6), source_ref=f"r{index}",
        )

    assert db.last_viewing_id(1) == 2
    db.cancel_viewing(2)
    assert db.last_viewing_id(1) == 1
    assert db.last_viewing_id(99) is None
    assert db.set_rating(1, 3.5) is True
    assert db.get_viewing(1)["rating"] == 3.5
    assert db.set_rating(99, 3.5) is False


def test_update_viewing_and_same_day_check_excluding_itself(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", "1")])
    db.save_movie(MovieDetails(1, "Heat", "Heat", 1995, 170, (), ()))
    db.save_movie(MovieDetails(2, "Alien", "Alien", 1979, 117, (), ()))
    db.add_viewing(
        user_id=1, tmdb_id=1, watched_on=date(2026, 7, 1), watched_on_source="sent_at",
        rating=3, sent_at=datetime(2026, 7, 6), source_ref="r1",
    )

    assert db.has_viewing_same_day(1, 1, date(2026, 7, 1)) is True
    assert db.has_viewing_same_day(1, 1, date(2026, 7, 1), exclude_id=1) is False
    assert db.update_viewing(1, 2, date(2026, 7, 2), "body") is True

    viewing = db.get_viewing(1)
    assert (viewing["tmdb_id"], viewing["watched_on"], viewing["rating"]) == (2, "2026-07-02", 3)
    assert db.query("SELECT watched_on_source FROM viewing")[0]["watched_on_source"] == "body"
    assert db.update_viewing(99, 2, date(2026, 7, 2), "body") is False


def test_file_database_uses_the_write_ahead_log(tmp_path):
    """Bot e API aprono lo stesso file da due processi: in WAL chi legge non aspetta chi scrive."""
    db = Database.open(tmp_path / "w.sqlite")

    assert db.query("PRAGMA journal_mode") == [{"journal_mode": "wal"}]
    db.close()


def test_a_connection_can_be_closed_from_another_thread(tmp_path):
    """L'API apre la connessione in una dependency e la chiude in un altro thread del pool di FastAPI."""
    db = Database.open(tmp_path / "w.sqlite", check_same_thread=False)
    thread = threading.Thread(target=db.close)
    thread.start()
    thread.join()


def test_saving_a_series_again_replaces_genres_and_creators(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")

    db.save_series(breaking_bad())
    db.save_series(breaking_bad(genres=((80, "Crime"),), creators=((1, "Altro"),)))

    assert db.series_genres(1396) == ["Crime"]
    assert db.series_creators(1396) == ["Altro"]
    assert db.has_series(1396) is True
    assert db.has_series(1) is False


def test_save_episode_returns_a_stable_id_and_updates_runtime(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.save_series(breaking_bad())

    first = db.save_episode(1396, 2, 5, 47)
    again = db.save_episode(1396, 2, 5, 50)

    assert again == first
    runtime = db.query("SELECT runtime_minutes FROM episode WHERE id = ?", (first,))[0]["runtime_minutes"]
    assert runtime == 50


def test_episode_viewing_with_same_source_ref_is_not_added_twice(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_series(breaking_bad())
    user_id = db.user_id_by_whatsapp("Mario Rossi")

    assert add_episode(db, user_id) is True
    assert add_episode(db, user_id) is False
    assert len(db.list_episode_viewings()) == 1
    assert db.has_episode_viewing("eref-1") is True


def test_episode_data_survives_reopening(tmp_path):
    path = tmp_path / "w.sqlite"
    db = Database.open(path)
    db.sync_users([MARIO])
    db.save_series(breaking_bad())
    add_episode(db, db.user_id_by_whatsapp("Mario Rossi"))
    db.commit()
    db.close()

    reopened = Database.open(path)

    assert [v["title"] for v in reopened.list_episode_viewings()] == ["Breaking Bad"]


def test_list_episode_viewings_returns_series_and_numbers(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_series(breaking_bad())
    add_episode(db, db.user_id_by_whatsapp("Mario Rossi"))

    rows = db.list_episode_viewings()

    assert len(rows) == 1
    assert (rows[0]["user"], rows[0]["season_number"], rows[0]["episode_number"]) == ("mario", 2, 5)


def test_get_episode_viewing_returns_the_joined_row_or_none(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_series(breaking_bad())
    add_episode(db, db.user_id_by_whatsapp("Mario Rossi"))

    viewing = db.get_episode_viewing(1)

    assert (viewing["user"], viewing["title"], viewing["year"], viewing["season"], viewing["episode"]) == (
        "mario",
        "Breaking Bad",
        2008,
        2,
        5,
    )
    assert viewing["watched_on"] == "2026-07-05"
    assert viewing["deleted_at"] is None
    assert db.get_episode_viewing(99) is None


def test_cancel_episode_viewing_marks_it_deleted_once(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO])
    db.save_series(breaking_bad())
    add_episode(db, db.user_id_by_whatsapp("Mario Rossi"))

    assert db.cancel_episode_viewing(1) is True
    assert db.cancel_episode_viewing(1) is False
    assert db.cancel_episode_viewing(99) is False
    assert db.get_episode_viewing(1)["deleted_at"] is not None
    assert db.list_episode_viewings() == []


def test_episode_same_day_check_matches_user_episode_and_date_and_ignores_deleted(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([MARIO, UserConfig("franco", "Franco Rossi", None)])
    db.save_series(breaking_bad())
    mario, franco = db.user_id_by_whatsapp("Mario Rossi"), db.user_id_by_whatsapp("Franco Rossi")
    episode_id = db.save_episode(1396, 2, 5, 47)
    db.add_episode_viewing(
        user_id=mario, episode_id=episode_id, watched_on=date(2026, 7, 5), watched_on_source="body",
        rating=None, sent_at=datetime(2026, 7, 6), source_ref="e1",
    )

    assert db.has_episode_viewing_same_day(mario, episode_id, date(2026, 7, 5)) is True
    assert db.has_episode_viewing_same_day(mario, episode_id, date(2026, 7, 6)) is False
    assert db.has_episode_viewing_same_day(franco, episode_id, date(2026, 7, 5)) is False

    db.query("UPDATE episode_viewing SET deleted_at = '2026-08-01'")
    assert db.has_episode_viewing_same_day(mario, episode_id, date(2026, 7, 5)) is False


def test_set_episode_rating_and_last_episode_viewing_id(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", "1")])
    db.save_series(breaking_bad())
    episode_id = db.save_episode(1396, 2, 5, 47)
    for index in (1, 2):
        db.add_episode_viewing(
            user_id=1, episode_id=episode_id, watched_on=date(2026, 7, index), watched_on_source="body",
            rating=None, sent_at=datetime(2026, 7, 6), source_ref=f"e{index}",
        )

    assert db.last_episode_viewing_id(1) == 2
    db.cancel_episode_viewing(2)
    assert db.last_episode_viewing_id(1) == 1
    assert db.last_episode_viewing_id(99) is None
    assert db.set_episode_rating(1, 3.5) is True
    assert db.get_episode_viewing(1)["rating"] == 3.5
    assert db.set_episode_rating(99, 3.5) is False


def test_update_episode_viewing_and_same_day_check_excluding_itself(tmp_path):
    db = Database.open(tmp_path / "w.sqlite")
    db.sync_users([UserConfig("mario", "Mario Rossi", "1")])
    db.save_series(breaking_bad())
    first = db.save_episode(1396, 2, 5, 47)
    second = db.save_episode(1396, 2, 6, 48)
    db.add_episode_viewing(
        user_id=1, episode_id=first, watched_on=date(2026, 7, 1), watched_on_source="sent_at",
        rating=3, sent_at=datetime(2026, 7, 6), source_ref="e1",
    )

    assert db.has_episode_viewing_same_day(1, first, date(2026, 7, 1)) is True
    assert db.has_episode_viewing_same_day(1, first, date(2026, 7, 1), exclude_id=1) is False
    assert db.update_episode_viewing(1, second, date(2026, 7, 2), "body") is True

    viewing = db.get_episode_viewing(1)
    assert (viewing["episode_id"], viewing["watched_on"], viewing["rating"]) == (second, "2026-07-02", 3)
    assert db.query("SELECT watched_on_source FROM episode_viewing")[0]["watched_on_source"] == "body"
    assert db.update_episode_viewing(99, second, date(2026, 7, 2), "body") is False
