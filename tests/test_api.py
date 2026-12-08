from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from watchlog.api import create_app
from watchlog.config import UserConfig
from watchlog.dates import local_today
from watchlog.db import Database
from watchlog.tmdb import Candidate, EpisodeDetails, MovieDetails, SeriesDetails, TmdbError


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "w.sqlite"
    db = Database.open(path)
    db.sync_users([UserConfig("mario", "Mario Rossi", "111"), UserConfig("franco", "Franco Rossi", "222")])
    db.save_movie(MovieDetails(1, "Heat", "Heat", 1995, 170, ((28, "Azione"),), ((488, "Michael Mann"),)))
    db.save_movie(MovieDetails(2, "Il sorpasso", "Il sorpasso", 1962, 105, ((35, "Commedia"),), ((1, "Dino Risi"),)))
    viewings = [
        ("Mario Rossi", 1, date(2026, 7, 5), 4.0),
        ("Mario Rossi", 2, date(2026, 7, 6), None),
        ("Franco Rossi", 1, date(2026, 8, 1), 3.5),
    ]
    for index, (user, tmdb_id, day, rating) in enumerate(viewings):
        db.add_viewing(
            user_id=db.user_id_by_whatsapp(user),
            tmdb_id=tmdb_id,
            watched_on=day,
            watched_on_source="body",
            rating=rating,
            sent_at=datetime(2026, 8, 2),
            source_ref=f"r{index}",
        )
    db.commit()
    db.close()
    return path


@pytest.fixture
def client(db_path):
    return TestClient(create_app(db_path))


@pytest.fixture
def series_db_path(tmp_path):
    path = tmp_path / "series.sqlite"
    db = Database.open(path)
    db.sync_users([UserConfig("mario", "Mario Rossi", "111"), UserConfig("franco", "Franco Rossi", "222")])
    db.save_series(SeriesDetails(1, "Breaking Bad", "Breaking Bad", 2008, ((18, "Drammatico"),), ((66633, "Vince Gilligan"),)))
    e1 = db.save_episode(1, 2, 5, 47)
    e2 = db.save_episode(1, 2, 6, 48)
    for index, (user, episode_id, day, rating) in enumerate(
        [
            ("Mario Rossi", e1, date(2026, 7, 5), 4.0),
            ("Mario Rossi", e2, date(2026, 7, 6), None),
            ("Franco Rossi", e1, date(2026, 8, 1), 3.5),
        ]
    ):
        db.add_episode_viewing(
            user_id=db.user_id_by_whatsapp(user),
            episode_id=episode_id,
            watched_on=day,
            watched_on_source="body",
            rating=rating,
            sent_at=datetime(2026, 8, 2),
            source_ref=f"e{index}",
        )
    db.commit()
    db.close()
    return path


@pytest.fixture
def series_client(series_db_path):
    return TestClient(create_app(series_db_path))


@pytest.fixture
def series_write_api(series_db_path):
    fake = FakeClient()
    return TestClient(create_app(series_db_path, client_factory=lambda: fake)), fake


@pytest.fixture
def all_db_path(tmp_path):
    """Un database con un film e un episodio di serie, per le statistiche combinate."""
    path = tmp_path / "all.sqlite"
    db = Database.open(path)
    db.sync_users([UserConfig("mario", "Mario Rossi", "111"), UserConfig("franco", "Franco Rossi", "222")])
    db.save_movie(MovieDetails(1, "Heat", "Heat", 1995, 170, ((28, "Azione"),), ((488, "Michael Mann"),)))
    db.add_viewing(
        user_id=db.user_id_by_whatsapp("Mario Rossi"),
        tmdb_id=1,
        watched_on=date(2026, 7, 5),
        watched_on_source="body",
        rating=4.0,
        sent_at=datetime(2026, 8, 2),
        source_ref="m1",
    )
    db.save_series(SeriesDetails(10, "Breaking Bad", "Breaking Bad", 2008, ((18, "Drammatico"),), ((66633, "Vince Gilligan"),)))
    episode = db.save_episode(10, 1, 1, 47)
    db.add_episode_viewing(
        user_id=db.user_id_by_whatsapp("Mario Rossi"),
        episode_id=episode,
        watched_on=date(2026, 7, 6),
        watched_on_source="body",
        rating=3.5,
        sent_at=datetime(2026, 8, 2),
        source_ref="e1",
    )
    db.commit()
    db.close()
    return path


@pytest.fixture
def all_client(all_db_path):
    return TestClient(create_app(all_db_path))


class TestUsers:
    def test_lists_the_names_in_alphabetical_order(self, client):
        response = client.get("/api/users")

        assert response.status_code == 200
        assert response.json() == ["franco", "mario"]


class TestStats:
    def test_without_user_gives_the_group_numbers_and_rankings(self, client):
        body = client.get("/api/stats").json()

        assert body["stats"]["viewings"] == 3
        assert body["stats"]["distinct_films"] == 2
        assert body["stats"]["runtime_minutes"] == 170 + 105 + 170
        assert body["group"]["users"] == [
            {"name": "mario", "viewings": 2, "runtime_minutes": 275},
            {"name": "franco", "viewings": 1, "runtime_minutes": 170},
        ]
        assert body["group"]["seen_by_all"] == ["Heat"]

    def test_with_user_gives_only_their_numbers_and_no_rankings(self, client):
        body = client.get("/api/stats", params={"user": "franco"}).json()

        assert body["stats"]["viewings"] == 1
        assert body["stats"]["average_rating"] == 3.5
        assert body["group"] is None

    def test_period_limits_by_watched_date_inclusive(self, client):
        body = client.get("/api/stats", params={"since": "2026-07-06", "until": "2026-08-01"}).json()

        assert body["stats"]["viewings"] == 2

    def test_lists_are_named_objects(self, client):
        stats = client.get("/api/stats", params={"user": "mario"}).json()["stats"]

        assert stats["top_genres"] == [{"name": "Azione", "count": 1}, {"name": "Commedia", "count": 1}]
        assert stats["top_directors"][0] == {"name": "Dino Risi", "count": 1}
        assert stats["decades"] == [{"decade": 1960, "count": 1}, {"decade": 1990, "count": 1}]
        assert stats["per_month"] == [{"month": "2026-07", "viewings": 2, "minutes": 275}]
        assert stats["busiest_days"][0] == {"day": "2026-07-05", "count": 1}
        assert stats["longest_streak"] == {"days": 2, "start": "2026-07-05", "end": "2026-07-06"}
        assert stats["longest_film"] == {"title": "Heat", "minutes": 170}
        assert stats["weekdays"] == [1, 0, 0, 0, 0, 0, 1]  # lunedì 6/7 in testa, domenica 5/7 in coda
        assert {"period": "giorno", "count": 1, "start": "2026-07-05", "end": "2026-07-05"} in stats["records"]

    def test_unknown_user_is_not_found(self, client):
        response = client.get("/api/stats", params={"user": "nessuno"})

        assert response.status_code == 404
        assert "nessuno" in response.json()["detail"]

    def test_invalid_date_is_rejected(self, client):
        assert client.get("/api/stats", params={"since": "05/07/2026"}).status_code == 422


class TestViewings:
    def test_newest_first_with_every_field(self, client):
        body = client.get("/api/viewings").json()

        assert [row["watched_on"] for row in body] == ["2026-08-01", "2026-07-06", "2026-07-05"]
        assert body[0] == {
            "id": 3,
            "watched_on": "2026-08-01",
            "user": "franco",
            "title": "Heat",
            "year": 1995,
            "rating": 3.5,
            "season": None,
            "episode": None,
        }

    def test_filters_by_user_period_and_title(self, client):
        assert len(client.get("/api/viewings", params={"user": "mario"}).json()) == 2
        assert len(client.get("/api/viewings", params={"until": "2026-07-05"}).json()) == 1
        assert [row["title"] for row in client.get("/api/viewings", params={"title": "sorpas"}).json()] == ["Il sorpasso"]

    def test_unknown_user_is_not_found(self, client):
        assert client.get("/api/viewings", params={"user": "nessuno"}).status_code == 404


class TestSeriesStats:
    def test_serie_returns_only_series_numbers(self, series_client):
        body = series_client.get("/api/stats", params={"tipo": "serie"}).json()

        assert body["stats"] is None
        assert body["series"]["episodes"] == 3
        assert body["series"]["distinct_episodes"] == 2
        assert body["series"]["distinct_series"] == 1
        assert body["series"]["runtime_minutes"] == 47 + 48 + 47
        assert body["series_group"]["users"] == [
            {"name": "mario", "episodes": 2, "runtime_minutes": 95},
            {"name": "franco", "episodes": 1, "runtime_minutes": 47},
        ]
        assert body["series_group"]["seen_by_all"] == ["Breaking Bad"]

    def test_film_returns_only_movie_numbers(self, series_client):
        body = series_client.get("/api/stats", params={"tipo": "film"}).json()

        assert body["series"] is None
        assert body["stats"]["viewings"] == 0

    def test_tutto_returns_films_and_series_combined(self, series_client):
        body = series_client.get("/api/stats").json()

        assert body["series"] is None
        assert body["series_group"] is None
        assert body["stats"]["viewings"] == 3  # 0 film + 3 episodi
        assert body["stats"]["runtime_minutes"] == 47 + 48 + 47
        assert body["stats"]["distinct_films"] == 1  # una sola serie
        assert body["group"]["users"] == [
            {"name": "mario", "viewings": 2, "runtime_minutes": 95},
            {"name": "franco", "viewings": 1, "runtime_minutes": 47},
        ]

    def test_invalid_tipo_is_rejected(self, series_client):
        assert series_client.get("/api/stats", params={"tipo": "boh"}).status_code == 422


class TestAllStats:
    def test_tutto_sums_films_and_series(self, all_client):
        body = all_client.get("/api/stats").json()

        assert body["series"] is None
        assert body["stats"]["viewings"] == 2  # 1 film + 1 episodio
        assert body["stats"]["runtime_minutes"] == 170 + 47
        assert body["stats"]["distinct_films"] == 2  # un film + una serie
        assert body["stats"]["top_genres"] == [
            {"name": "Azione", "count": 1},
            {"name": "Drammatico", "count": 1},
        ]
        # il film (5/7) e l'episodio (6/7) fanno una serie di due giorni consecutivi
        assert body["stats"]["longest_streak"] == {"days": 2, "start": "2026-07-05", "end": "2026-07-06"}

    def test_film_and_serie_keep_the_separate_views(self, all_client):
        assert all_client.get("/api/stats", params={"tipo": "film"}).json()["series"] is None
        assert all_client.get("/api/stats", params={"tipo": "serie"}).json()["stats"] is None


class TestSeriesViewings:
    def test_serie_returns_episode_rows_with_season_and_episode(self, series_client):
        body = series_client.get("/api/viewings", params={"tipo": "serie"}).json()

        assert [row["watched_on"] for row in body] == ["2026-08-01", "2026-07-06", "2026-07-05"]
        assert body[0] == {
            "id": 3,
            "watched_on": "2026-08-01",
            "user": "franco",
            "title": "Breaking Bad",
            "year": 2008,
            "rating": 3.5,
            "season": 2,
            "episode": 5,
        }

    def test_film_returns_no_series(self, series_client):
        assert series_client.get("/api/viewings", params={"tipo": "film"}).json() == []

    def test_tutto_returns_films_and_series_together(self, series_client):
        assert [row["title"] for row in series_client.get("/api/viewings").json()] == [
            "Breaking Bad",
            "Breaking Bad",
            "Breaking Bad",
        ]

    def test_invalid_tipo_is_rejected(self, series_client):
        assert series_client.get("/api/viewings", params={"tipo": "boh"}).status_code == 422


class FakeClient:
    def __init__(self):
        self.search_calls = []
        self.details_calls = []

    def search(self, title):
        self.search_calls.append(title)
        if title == "Heat":
            return [Candidate(1, "Heat", None, "Heat", 1995, 1.0)]
        if title == "Roofman":
            return [Candidate(3, "Roofman", None, "Roofman", 2025, 1.0)]
        if title == "Ambigua":
            return [
                Candidate(4, "Ambigua", None, "Ambigua", 2025, 1.0),
                Candidate(5, "Ambigua", None, "Ambigua", 2025, 0.9),
            ]
        if title == "Guasto":
            raise TmdbError("TMDB non raggiungibile")
        return []

    def details(self, tmdb_id):
        self.details_calls.append(tmdb_id)
        title = "Roofman" if tmdb_id == 3 else f"Film {tmdb_id}"
        return MovieDetails(tmdb_id, title, title, 2025, 120, ((18, "Drammatico"),), ((1, "Regista"),))

    def search_tv(self, title):
        if title == "Breaking Bad":
            return [Candidate(10, "Breaking Bad", None, "Breaking Bad", 2008, 1.0)]
        return []

    def series_details(self, tmdb_id):
        return SeriesDetails(tmdb_id, "Breaking Bad", "Breaking Bad", 2008, ((18, "Drammatico"),), ((1, "Creatore"),))

    def season_episodes(self, tmdb_id, season_number):
        return [EpisodeDetails(5, 47), EpisodeDetails(6, 48)]


@pytest.fixture
def write_api(db_path):
    fake = FakeClient()
    return TestClient(create_app(db_path, client_factory=lambda: fake)), fake


def post_viewing(client, **overrides):
    body = {"user": "mario", "film": "Roofman (2025)", "watched_on": "2026-08-02"}
    body.update(overrides)
    return client.post("/api/viewings", json=body)


class TestAddViewing:
    def test_a_resolved_film_is_recorded_and_appears_in_the_list(self, write_api):
        client, fake = write_api

        response = post_viewing(client, rating=4.5)

        assert response.status_code == 201
        assert "Roofman (2025)" in response.json()["message"]
        row = next(v for v in client.get("/api/viewings").json() if v["title"] == "Roofman")
        assert (row["user"], row["watched_on"], row["rating"]) == ("mario", "2026-08-02", 4.5)
        assert fake.details_calls == [3]

    def test_missing_date_uses_today(self, write_api):
        client, _ = write_api

        response = post_viewing(client, watched_on=None)

        assert response.status_code == 201
        row = next(v for v in client.get("/api/viewings").json() if v["title"] == "Roofman")
        assert row["watched_on"] == local_today().isoformat()

    def test_an_ambiguous_film_returns_the_candidates_and_the_chosen_id_is_recorded(self, write_api):
        client, fake = write_api

        first = post_viewing(client, film="Ambigua (2025)")

        assert first.status_code == 409
        detail = first.json()["detail"]
        assert detail["status"] == "ambiguous"
        assert [c["tmdb_id"] for c in detail["candidates"]] == [4, 5]

        chosen = post_viewing(client, film="Ambigua (2025)", tmdb_id=4)

        assert chosen.status_code == 201
        assert fake.details_calls == [4]
        assert any(v["title"] == "Film 4" for v in client.get("/api/viewings").json())

    def test_a_same_day_viewing_asks_before_recording_it_again(self, write_api):
        client, _ = write_api

        first = client.post(
            "/api/viewings",
            json={"user": "franco", "film": "Heat (1995)", "watched_on": "2026-08-01"},
        )
        assert first.status_code == 409
        assert first.json()["detail"]["status"] == "duplicate"

        confirmed = client.post(
            "/api/viewings",
            json={"user": "franco", "film": "Heat (1995)", "watched_on": "2026-08-01", "confirm_duplicate": True},
        )
        assert confirmed.status_code == 201
        rows = [v for v in client.get("/api/viewings").json() if v["user"] == "franco" and v["title"] == "Heat"]
        assert len(rows) == 2

    def test_a_film_not_found_on_tmdb_is_rejected(self, write_api):
        client, _ = write_api

        response = post_viewing(client, film="Sconosciuto (2020)")

        assert response.status_code == 409
        assert response.json()["detail"]["status"] == "rejected"
        assert "TMDB" in response.json()["detail"]["message"]

    def test_an_unknown_user_is_not_found(self, write_api):
        client, _ = write_api

        assert post_viewing(client, user="nessuno").status_code == 404

    @pytest.mark.parametrize("film", ["Roofman", "Roofman 2025", "(2025)"])
    def test_the_film_must_be_written_as_title_and_year(self, write_api, film):
        client, _ = write_api

        assert post_viewing(client, film=film).status_code == 422

    @pytest.mark.parametrize("rating", [0, 0.3, 5.5, 6])
    def test_the_rating_must_be_a_half_step_between_half_and_five(self, write_api, rating):
        client, _ = write_api

        assert post_viewing(client, rating=rating).status_code == 422

    def test_a_tmdb_failure_is_reported_without_recording(self, write_api):
        client, _ = write_api

        response = post_viewing(client, film="Guasto (2025)")

        assert response.status_code == 502
        assert "TMDB" in response.json()["detail"]
        assert not any(v["title"] == "Guasto" for v in client.get("/api/viewings").json())


IMPORT_USERS = """users:
  - {name: mario, whatsapp: "Mario Rossi"}
  - {name: franco, whatsapp: "Franco Rossi"}
"""

IMPORT_CHAT = (
    "02/08/26, 10:00 - Mario Rossi: 05/07/2026 - Roofman (2025)\n"
    "02/08/26, 10:01 - Franco Rossi: 01/08/2026 - Heat (1995)\n"
    "02/08/26, 10:02 - Giuseppe Verdi: 05/07/2026 - Roofman (2025)\n"
)


@pytest.fixture
def import_api(db_path, tmp_path):
    users = tmp_path / "users.yaml"
    users.write_text(IMPORT_USERS, encoding="utf-8")
    fake = FakeClient()
    app = create_app(
        db_path,
        client_factory=lambda: fake,
        users_path=users,
        corrections_path=tmp_path / "corrections.yaml",
    )
    return TestClient(app), fake


class TestImportChat:
    def test_dry_run_reports_without_writing(self, import_api):
        client, _ = import_api

        response = client.post("/api/import", params={"dry_run": True}, json={"chat": IMPORT_CHAT})

        assert response.status_code == 200
        body = response.json()
        assert body["text"].startswith("Import (dry-run: nessuna scrittura)")
        assert body["summary"] == {
            "entries": 3,
            "inserted": 1,
            "duplicates": 0,
            "new_movies": 1,
            "new_series": 0,
            "unmapped": 1,
            "unresolved": 0,
            "unresolved_viewings": 0,
            "unresolved_series": 0,
            "unresolved_series_viewings": 0,
            "wrong_type": 0,
            "missing_episodes": 0,
            "probable_duplicates": 1,
            "suspicious_dates": 0,
            "anomalies": 0,
        }
        assert not any(v["title"] == "Roofman" for v in client.get("/api/viewings").json())

    def test_import_writes_and_reports(self, import_api):
        client, fake = import_api

        response = client.post("/api/import", json={"chat": IMPORT_CHAT})

        assert response.status_code == 200
        body = response.json()
        assert body["text"].startswith("Import\n")
        assert body["summary"]["inserted"] == 1
        assert body["summary"]["probable_duplicates"] == 1
        rows = [v for v in client.get("/api/viewings").json() if v["title"] == "Roofman"]
        assert [(v["user"], v["watched_on"]) for v in rows] == [("mario", "2026-07-05")]
        assert fake.details_calls == [3]

    def test_importing_twice_adds_nothing(self, import_api):
        client, _ = import_api
        client.post("/api/import", json={"chat": IMPORT_CHAT})

        response = client.post("/api/import", json={"chat": IMPORT_CHAT})

        body = response.json()
        assert (body["summary"]["inserted"], body["summary"]["duplicates"]) == (0, 1)
        assert len([v for v in client.get("/api/viewings").json() if v["title"] == "Roofman"]) == 1

    def test_a_missing_users_file_is_reported(self, db_path, tmp_path):
        client = TestClient(
            create_app(
                db_path,
                client_factory=lambda: FakeClient(),
                users_path=tmp_path / "manca.yaml",
                corrections_path=tmp_path / "corrections.yaml",
            )
        )

        response = client.post("/api/import", json={"chat": IMPORT_CHAT})

        assert response.status_code == 503
        assert "manca.yaml" in response.json()["detail"]

    def test_a_tmdb_failure_does_not_write_anything(self, import_api):
        client, _ = import_api
        chat = "02/08/26, 10:00 - Mario Rossi: 05/07/2026 - Guasto (2025)\n"

        response = client.post("/api/import", json={"chat": chat})

        assert response.status_code == 502
        assert "TMDB" in response.json()["detail"]
        assert not any(v["title"] == "Guasto" for v in client.get("/api/viewings").json())

    def test_a_too_large_chat_is_rejected(self, import_api, monkeypatch):
        client, _ = import_api
        monkeypatch.setattr("watchlog.api.MAX_IMPORT_CHARS", 10)

        response = client.post("/api/import", json={"chat": IMPORT_CHAT})

        assert response.status_code == 413


SERIES_IMPORT_CHAT = "02/08/26, 10:00 - Mario Rossi: 05/07/2026 - Breaking Bad (2008) S02E05\n"


class TestSeriesImportChat:
    def test_import_serie_writes_an_episode(self, import_api):
        client, _ = import_api

        response = client.post("/api/import", params={"tipo": "serie"}, json={"chat": SERIES_IMPORT_CHAT})

        assert response.status_code == 200
        body = response.json()
        assert body["summary"]["inserted"] == 1
        assert body["summary"]["new_series"] == 1
        rows = client.get("/api/viewings", params={"tipo": "serie"}).json()
        assert [(v["title"], v["season"], v["episode"]) for v in rows] == [("Breaking Bad", 2, 5)]

    def test_import_serie_flags_a_film_line_as_wrong_type(self, import_api):
        client, _ = import_api
        chat = SERIES_IMPORT_CHAT + "02/08/26, 10:01 - Franco Rossi: 01/08/2026 - Heat (1995)\n"

        response = client.post("/api/import", params={"tipo": "serie"}, json={"chat": chat})

        assert response.status_code == 200
        assert response.json()["summary"]["wrong_type"] == 1

    def test_invalid_tipo_is_rejected(self, import_api):
        client, _ = import_api

        assert client.post("/api/import", params={"tipo": "boh"}, json={"chat": SERIES_IMPORT_CHAT}).status_code == 422


def post_episode(client, **overrides):
    body = {"user": "mario", "film": "Breaking Bad (2008) S02E05", "watched_on": "2026-08-02"}
    body.update(overrides)
    return client.post("/api/episodes", json=body)


class TestAddEpisode:
    def test_a_resolved_episode_is_recorded(self, series_write_api):
        client, _ = series_write_api

        response = post_episode(client, rating=4.5)

        assert response.status_code == 201
        assert "S02E05" in response.json()["message"]
        rows = client.get("/api/viewings", params={"tipo": "serie"}).json()
        assert any(
            v["user"] == "mario"
            and v["watched_on"] == "2026-08-02"
            and v["rating"] == 4.5
            and v["season"] == 2
            and v["episode"] == 5
            for v in rows
        )

    def test_missing_date_uses_today(self, series_write_api):
        client, _ = series_write_api

        response = post_episode(client, watched_on=None)

        assert response.status_code == 201
        rows = client.get("/api/viewings", params={"tipo": "serie"}).json()
        assert any(v["watched_on"] == local_today().isoformat() and v["season"] == 2 and v["episode"] == 5 for v in rows)

    @pytest.mark.parametrize("film", ["Breaking Bad", "Breaking Bad (2008)", "Breaking Bad 2008 S02E05"])
    def test_the_episode_must_have_the_season_episode_marker(self, series_write_api, film):
        client, _ = series_write_api

        assert post_episode(client, film=film).status_code == 422

    def test_an_unknown_user_is_not_found(self, series_write_api):
        client, _ = series_write_api

        assert post_episode(client, user="nessuno").status_code == 404

    @pytest.mark.parametrize("rating", [0, 0.3, 5.5, 6])
    def test_the_rating_must_be_a_half_step(self, series_write_api, rating):
        client, _ = series_write_api

        assert post_episode(client, rating=rating).status_code == 422


class TestEditEpisode:
    def test_changes_the_date(self, series_write_api):
        client, _ = series_write_api

        response = client.patch("/api/episodes/2", json={"watched_on": "2026-08-02"})

        assert response.status_code == 200
        row = next(v for v in client.get("/api/viewings", params={"tipo": "serie"}).json() if v["id"] == 2)
        assert row["watched_on"] == "2026-08-02"

    def test_an_unknown_episode_is_not_found(self, series_write_api):
        client, _ = series_write_api

        assert client.patch("/api/episodes/99", json={"watched_on": "2026-07-06"}).status_code == 404

    def test_a_future_date_is_rejected(self, series_write_api):
        client, _ = series_write_api
        future = (local_today() + timedelta(days=1)).isoformat()

        assert client.patch("/api/episodes/2", json={"watched_on": future}).status_code == 409


class TestCancelEpisode:
    def test_cancels_and_removes_from_the_list(self, series_write_api):
        client, _ = series_write_api

        response = client.delete("/api/episodes/1")

        assert response.status_code == 200
        assert "ID 1" in response.json()["message"]
        assert all(v["id"] != 1 for v in client.get("/api/viewings", params={"tipo": "serie"}).json())


class TestRateEpisode:
    def test_sets_the_rating(self, series_write_api):
        client, _ = series_write_api

        response = client.put("/api/episodes/2/rating", json={"rating": 4.5})

        assert response.status_code == 200
        row = next(v for v in client.get("/api/viewings", params={"tipo": "serie"}).json() if v["id"] == 2)
        assert row["rating"] == 4.5


def test_missing_database_is_reported_as_unavailable(tmp_path):
    client = TestClient(create_app(tmp_path / "manca.sqlite"))

    response = client.get("/api/stats")

    assert response.status_code == 503
    assert not (tmp_path / "manca.sqlite").exists()  # l'API non crea il database


def test_serves_the_web_page_next_to_the_api(db_path, tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<h1>WatchLog</h1>", encoding="utf-8")
    client = TestClient(create_app(db_path, web_dir=web))

    assert "WatchLog" in client.get("/").text
    assert client.get("/api/users").json() == ["franco", "mario"]


class TestEditViewing:
    def test_changes_the_date_of_any_users_viewing(self, write_api):
        client, _ = write_api

        response = client.patch("/api/viewings/3", json={"watched_on": "2026-08-02"})

        assert response.status_code == 200
        assert "ID 3" in response.json()["message"]
        row = next(v for v in client.get("/api/viewings").json() if v["id"] == 3)
        assert row["watched_on"] == "2026-08-02"

    def test_a_resolved_film_is_written_and_its_details_are_saved(self, write_api):
        client, fake = write_api

        response = client.patch("/api/viewings/1", json={"film": "Roofman (2025)"})

        assert response.status_code == 200
        row = next(v for v in client.get("/api/viewings").json() if v["id"] == 1)
        assert (row["title"], row["watched_on"], row["user"]) == ("Roofman", "2026-07-05", "mario")
        assert fake.details_calls == [3]

    def test_an_ambiguous_film_returns_the_candidates_and_the_chosen_id_is_used(self, write_api):
        client, fake = write_api

        first = client.patch("/api/viewings/1", json={"film": "Ambigua (2025)"})

        assert first.status_code == 409
        detail = first.json()["detail"]
        assert detail["status"] == "ambiguous"
        assert [c["tmdb_id"] for c in detail["candidates"]] == [4, 5]

        chosen = client.patch("/api/viewings/1", json={"film": "Ambigua (2025)", "tmdb_id": 4})

        assert chosen.status_code == 200
        assert fake.details_calls == [4]
        assert next(v for v in client.get("/api/viewings").json() if v["id"] == 1)["title"] == "Film 4"

    def test_a_same_day_duplicate_is_rejected(self, write_api):
        client, _ = write_api

        response = client.patch("/api/viewings/2", json={"film": "Heat (1995)", "watched_on": "2026-07-05"})

        assert response.status_code == 409
        assert "stesso film in quel giorno" in response.json()["detail"]["message"]

    def test_a_viewing_that_does_not_change_is_rejected(self, write_api):
        client, _ = write_api

        response = client.patch("/api/viewings/1", json={"watched_on": "2026-07-05"})

        assert response.status_code == 409
        assert "non cambia" in response.json()["detail"]["message"]

    def test_an_empty_change_is_rejected(self, write_api):
        client, _ = write_api

        assert client.patch("/api/viewings/1", json={}).status_code == 422

    def test_a_malformed_film_is_rejected(self, write_api):
        client, _ = write_api

        response = client.patch("/api/viewings/1", json={"film": "Roofman"})

        assert response.status_code == 409
        assert "Titolo (anno)" in response.json()["detail"]["message"]

    def test_a_future_date_is_rejected(self, write_api):
        client, _ = write_api
        future = (local_today() + timedelta(days=1)).isoformat()

        response = client.patch("/api/viewings/1", json={"watched_on": future})

        assert response.status_code == 409
        assert "futuro" in response.json()["detail"]["message"]

    def test_an_unknown_viewing_is_not_found(self, write_api):
        client, _ = write_api

        assert client.patch("/api/viewings/99", json={"watched_on": "2026-07-06"}).status_code == 404

    def test_a_cancelled_viewing_cannot_be_edited(self, write_api):
        client, _ = write_api
        assert client.delete("/api/viewings/1").status_code == 200

        response = client.patch("/api/viewings/1", json={"watched_on": "2026-07-06"})

        assert response.status_code == 409
        assert "già" in response.json()["detail"]["message"]


class TestCancelViewing:
    def test_cancels_and_removes_the_viewing_from_the_list(self, write_api):
        client, _ = write_api

        response = client.delete("/api/viewings/1")

        assert response.status_code == 200
        assert "ID 1" in response.json()["message"]
        assert [v["id"] for v in client.get("/api/viewings").json()] == [3, 2]

    def test_cancelling_twice_is_rejected(self, write_api):
        client, _ = write_api
        assert client.delete("/api/viewings/1").status_code == 200

        response = client.delete("/api/viewings/1")

        assert response.status_code == 409
        assert "già" in response.json()["detail"]["message"]

    def test_an_unknown_viewing_is_not_found(self, write_api):
        client, _ = write_api

        assert client.delete("/api/viewings/99").status_code == 404


class TestRateViewing:
    def test_sets_the_rating(self, write_api):
        client, _ = write_api

        response = client.put("/api/viewings/2/rating", json={"rating": 4.5})

        assert response.status_code == 200
        assert "4,5" in response.json()["message"]
        assert next(v for v in client.get("/api/viewings").json() if v["id"] == 2)["rating"] == 4.5

    @pytest.mark.parametrize("rating", [0, 0.3, 5.5, 6])
    def test_the_rating_must_be_a_half_step_between_half_and_five(self, write_api, rating):
        client, _ = write_api

        assert client.put("/api/viewings/1/rating", json={"rating": rating}).status_code == 422

    def test_an_unknown_viewing_is_not_found(self, write_api):
        client, _ = write_api

        assert client.put("/api/viewings/99/rating", json={"rating": 4}).status_code == 404

    def test_a_cancelled_viewing_cannot_be_rated(self, write_api):
        client, _ = write_api
        assert client.delete("/api/viewings/1").status_code == 200

        response = client.put("/api/viewings/1/rating", json={"rating": 4})

        assert response.status_code == 409
