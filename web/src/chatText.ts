// Il testo di una visione come si scrive nella chat WhatsApp: pronto da copiare e reimportare dal parser.
import type { Viewing } from "./api";
import { formatDate } from "./format";
import { filmLabel } from "./viewingEdit";

/** Il voto come in chat: intero senza decimali (`4`), mezzo punto con la virgola (`4,5`). */
export function formatChatRating(rating: number): string {
  return Number.isInteger(rating) ? String(rating) : String(rating).replace(".", ",");
}

/** Una riga sola `gg/mm/aaaa - Titolo (anno) [voto]`, la stessa che riconosce il parser. */
export function chatLine(viewing: Viewing): string {
  const rating = viewing.rating === null ? "" : ` [${formatChatRating(viewing.rating)}]`;
  return `${formatDate(viewing.watched_on)} - ${filmLabel(viewing)}${rating}`;
}
