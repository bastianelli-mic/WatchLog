"""Lettura dei file di configurazione: mappatura utenti, correzioni dei film, bot Discord."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from watchlog.resolver import normalize


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class UserConfig:
    name: str
    whatsapp: str
    discord_id: str | None
    aliases: tuple[str, ...] = ()  # altri nomi della stessa persona nella chat (per esempio "Tu" nell'export di chi esporta)


@dataclass(frozen=True)
class DiscordConfig:
    guild_id: int
    stats_channel_id: int
    input_channel_id: int | None = None  # senza, l'inserimento delle visioni dal bot è spento
    superusers: tuple[int, ...] = ()  # ID Discord di chi può annullare anche le visioni degli altri


DEFAULT_DISCORD_TOKEN_FILE = Path("local/discord_token")


class Corrections:
    """Associazioni manuali `titolo (anno)` -> id TMDB, per i film che il resolver non risolve da solo."""

    def __init__(self, by_key: dict[tuple[str, int], int]):
        self._by_key = by_key

    def get(self, title: str, year: int) -> int | None:
        return self._by_key.get((normalize(title), year))


class SeriesCorrections(Corrections):
    """Associazioni manuali `titolo (anno)` -> id TMDB della serie (stessa logica di Corrections)."""


GROUP_NAME = "gruppo"  # valore di `utente` nei comandi del bot per chiedere il gruppo intero


def load_users(path: Path) -> list[UserConfig]:
    users: list[UserConfig] = []
    for index, item in enumerate(_load_list(path, "users"), start=1):
        if not item.get("name"):
            raise ConfigError(f"{path}: utente #{index} senza 'name'")
        if str(item["name"]).lower() == GROUP_NAME:
            raise ConfigError(f"{path}: il nome {GROUP_NAME!r} è riservato al gruppo intero nei comandi del bot")
        if not item.get("whatsapp"):
            raise ConfigError(f"{path}: utente {item['name']!r} senza 'whatsapp'")
        discord_id = item.get("discord_id")
        aliases = item.get("aliases") or []
        if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            raise ConfigError(f"{path}: utente {item['name']!r}: 'aliases' deve essere una lista di nomi")
        users.append(
            UserConfig(
                str(item["name"]),
                str(item["whatsapp"]),
                None if discord_id is None else str(discord_id),
                tuple(aliases),
            )
        )
    _reject_duplicates(path, "name", [u.name for u in users])
    _reject_duplicates(path, "whatsapp", [u.whatsapp for u in users])
    _reject_duplicates(path, "nome nella chat", [name for u in users for name in (u.whatsapp, *u.aliases)])
    return users


def load_corrections(path: Path) -> Corrections:
    if not path.is_file():
        return Corrections({})
    by_key: dict[tuple[str, int], int] = {}
    for item in _load_list(path, "corrections"):
        if not all(item.get(field) for field in ("title", "year", "tmdb_id")):
            raise ConfigError(f"{path}: correzione {item.get('title')!r} senza title, year o tmdb_id")
        by_key[(normalize(str(item["title"])), int(item["year"]))] = int(item["tmdb_id"])
    return Corrections(by_key)


def load_series_corrections(path: Path) -> SeriesCorrections:
    """Come `load_corrections`, per le serie: legge la chiave `series_corrections` dello stesso file."""
    if not path.is_file():
        return SeriesCorrections({})
    by_key: dict[tuple[str, int], int] = {}
    for item in _load_list(path, "series_corrections"):
        if not all(item.get(field) for field in ("title", "year", "tmdb_id")):
            raise ConfigError(f"{path}: correzione serie {item.get('title')!r} senza title, year o tmdb_id")
        by_key[(normalize(str(item["title"])), int(item["year"]))] = int(item["tmdb_id"])
    return SeriesCorrections(by_key)


def load_discord_config(path: Path) -> DiscordConfig:
    """Legge ID del server e dei canali (statistiche, e facoltativamente visioni). Le altre chiavi vengono ignorate."""
    data = _read_yaml(path) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: atteso un elenco di chiavi (guild_id, stats_channel_id)")
    ids = {}
    for key in ("guild_id", "stats_channel_id"):
        value = data.get(key)
        if value is None:
            raise ConfigError(f"{path}: manca '{key}'")
        ids[key] = _discord_id(path, key, value)
    if data.get("input_channel_id") is not None:
        ids["input_channel_id"] = _discord_id(path, "input_channel_id", data["input_channel_id"])
    superusers = data.get("superusers")
    if superusers is not None:
        if not isinstance(superusers, list):
            raise ConfigError(f"{path}: 'superusers' deve essere una lista di ID Discord")
        ids["superusers"] = tuple(_discord_id(path, "superusers", value) for value in superusers)
    return DiscordConfig(**ids)


def _discord_id(path: Path, key: str, value) -> int:
    if isinstance(value, bool) or not (isinstance(value, int) or str(value).isdigit()):
        raise ConfigError(f"{path}: '{key}' deve essere un numero (ID Discord)")
    return int(value)


def load_discord_token(
    env: Mapping[str, str] = os.environ, token_file: Path = DEFAULT_DISCORD_TOKEN_FILE
) -> str:
    token = env.get("DISCORD_TOKEN", "").strip()
    if not token and token_file.is_file():
        token = token_file.read_text(encoding="utf-8").strip()
    if not token:
        raise ConfigError(f"Token Discord mancante: imposta DISCORD_TOKEN oppure scrivilo in {token_file}")
    return token


def _load_list(path: Path, key: str) -> list[dict]:
    data = _read_yaml(path)
    items = (data or {}).get(key) or []
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ConfigError(f"{path}: '{key}' deve essere una lista di voci")
    return items


def _read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        example = path.with_name(f"{path.stem}.example{path.suffix}")
        hint = f". Crealo dall'esempio: cp {example} {path}" if example.is_file() else ""
        raise ConfigError(f"File non trovato: {path}{hint}") from error
    except OSError as error:
        raise ConfigError(f"File non leggibile: {path} ({error.strerror})") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"{path}: YAML non valido: {error}") from error


def _reject_duplicates(path: Path, field: str, values: list[str]) -> None:
    for value in values:
        if values.count(value) > 1:
            raise ConfigError(f"{path}: {field} duplicato: {value!r}")
