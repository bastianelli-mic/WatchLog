import type { ViewingPatch } from "./api";

export interface EditableViewing {
  watched_on: string;
  title: string;
  year: number | null;
  season: number | null;
  episode: number | null;
}

export interface EditDraft {
  watched_on: string;
  film: string;
}

/** Il titolo come si scrive in chat: `Titolo (anno)`, con `SxxEyy` in più per gli episodi. */
export function filmLabel(viewing: EditableViewing): string {
  const base = viewing.year === null ? viewing.title : `${viewing.title} (${viewing.year})`;
  return viewing.season === null || viewing.episode === null
    ? base
    : `${base} S${pad(viewing.season)}E${pad(viewing.episode)}`;
}

/** True se il testo ha il marcatore di un episodio, come `Titolo (anno) S02E05`. */
export function isEpisodeText(film: string): boolean {
  return /\(\d{4}\)\s*S\d{1,2}E\d{1,3}\s*$/i.test(film.trim());
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

/** Solo i campi cambiati; `null` se non è cambiato nulla. Il film non viene risolto di nuovo se è uguale. */
export function buildEditBody(viewing: EditableViewing, draft: EditDraft): ViewingPatch | null {
  const body: ViewingPatch = {};
  if (draft.watched_on && draft.watched_on !== viewing.watched_on) body.watched_on = draft.watched_on;
  const film = draft.film.trim();
  if (film && film !== filmLabel(viewing)) body.film = film;
  return Object.keys(body).length === 0 ? null : body;
}
