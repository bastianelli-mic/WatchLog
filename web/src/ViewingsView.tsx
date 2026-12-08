import { Fragment, useEffect, useRef, useState } from "react";
import { apiUrl, useApi, type Tipo, type Viewing } from "./api";
import { chatLine } from "./chatText";
import { CopyPanel } from "./CopyPanel";
import { formatDate, formatNumber, formatRating } from "./format";
import type { Range } from "./period";
import { ViewingPanel, type PanelMode } from "./ViewingPanel";

export function ViewingsView({
  user,
  range,
  tipo,
  onEdited,
}: {
  user: string;
  range: Range;
  tipo: Tipo;
  onEdited: (message: string) => void;
}) {
  const [title, setTitle] = useState("");
  const [active, setActive] = useState<{ id: number; mode: PanelMode | "copy" } | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const copyTimer = useRef<number | null>(null);
  const search = useDebounced(title.trim(), 250);
  const { data, error, loading } = useApi<Viewing[]>(apiUrl("/api/viewings", { user, ...range, title: search, tipo }));
  const showUser = user === "";
  const columns = showUser ? 7 : 6;

  useEffect(() => () => {
    if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
  }, []);

  function pick(id: number, mode: PanelMode) {
    setActive((current) => (current?.id === id && current.mode === mode ? null : { id, mode }));
  }

  function markCopied(id: number) {
    setCopiedId(id);
    if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopiedId(null), 2000);
  }

  async function writeClipboard(text: string): Promise<boolean> {
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // si prosegue con il ripiego
      }
    }
    return copyLegacy(text);
  }

  /** Copia con `document.execCommand`: è l'unico metodo che funziona anche su `http://` (contesto non sicuro). */
  function copyLegacy(text: string): boolean {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    try {
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      area.remove();
    }
  }

  function copy(viewing: Viewing, fromPanel = false) {
    const text = chatLine(viewing);
    void writeClipboard(text).then((ok) => {
      if (ok) {
        markCopied(viewing.id);
        if (fromPanel) setActive(null);
        setAnnouncement(`Copiato: ${text}`);
      } else {
        setActive({ id: viewing.id, mode: "copy" });
        setAnnouncement("Appunti non disponibili: seleziona il testo e copialo a mano.");
      }
    });
  }

  return (
    <section className="card">
      <p className="sr-only" aria-live="polite">
        {announcement}
      </p>
      <div className="list-head">
        <input
          type="search"
          className="search"
          placeholder="Cerca un titolo"
          aria-label="Cerca un titolo"
          value={title}
          onChange={(event) => {
            setTitle(event.target.value);
            setActive(null);
          }}
        />
        {data && <span className="muted">{data.length === 1 ? "1 visione" : `${formatNumber(data.length)} visioni`}</span>}
      </div>
      {error ? (
        <p className="notice">{error}</p>
      ) : !data ? (
        <p className="notice muted">Caricamento…</p>
      ) : data.length === 0 ? (
        <p className="notice muted">Nessuna visione trovata con questi filtri.</p>
      ) : (
        <>
          <p className="list-legend muted">
            <code>#</code> è la posizione in questo elenco (<code>1</code> = la più vecchia). <code>ID</code>{" "}
            identifica la visione: non cambia con i filtri ed è lo stesso numero di <code>/visioni</code>,{" "}
            <code>/modifica</code> e <code>/annulla</code>.
          </p>
          <div className={loading ? "table-scroll dim" : "table-scroll"}>
            <table className="viewings">
              <thead>
                <tr>
                  <th className="num fit" title="Posizione nell'elenco filtrato: 1 = la più vecchia">
                    #
                  </th>
                  <th className="num fit" title="Identificativo fisso della visione: non cambia con i filtri">
                    ID
                  </th>
                  <th className="fit">Data</th>
                  {showUser && <th className="fit">Utente</th>}
                  <th>Film</th>
                  <th className="num fit">Voto</th>
                  <th className="fit">Azioni</th>
                </tr>
              </thead>
              <tbody>
                {data.map((row, index) => (
                  <Fragment key={row.id}>
                    <tr>
                      <td className="num fit muted">#{data.length - index}</td>
                      <td className="num fit muted">{row.id}</td>
                      <td className="num-text fit">{formatDate(row.watched_on)}</td>
                      {showUser && <td className="fit">{row.user}</td>}
                      <td>
                        {row.title}
                        {row.year !== null && <span className="muted"> ({row.year})</span>}
                        {row.season !== null && row.episode !== null && (
                          <span className="muted">
                            {" "}
                            S{pad(row.season)}E{pad(row.episode)}
                          </span>
                        )}
                      </td>
                      <td className="num fit">
                        {row.rating === null ? <span className="muted">—</span> : formatRating(row.rating)}
                      </td>
                      <td className="fit actions">
                        <div className="row-actions">
                          <button
                            type="button"
                            className="button small copy"
                            onClick={() => copy(row)}
                          >
                            {copiedId === row.id ? "✓ Copiato" : "Copia"}
                          </button>
                          <button
                            type="button"
                            className="button small"
                            aria-expanded={active?.id === row.id && active.mode === "edit"}
                            onClick={() => pick(row.id, "edit")}
                          >
                            Modifica
                          </button>
                          <button
                            type="button"
                            className="button small"
                            aria-expanded={active?.id === row.id && active.mode === "rating"}
                            onClick={() => pick(row.id, "rating")}
                          >
                            Voto
                          </button>
                          <button
                            type="button"
                            className="button small"
                            aria-expanded={active?.id === row.id && active.mode === "cancel"}
                            onClick={() => pick(row.id, "cancel")}
                          >
                            Annulla
                          </button>
                        </div>
                      </td>
                    </tr>
                    {active?.id === row.id && (
                      <tr className="panel-row">
                        <td colSpan={columns}>
                          {active.mode === "copy" ? (
                            <CopyPanel viewing={row} onRetry={() => copy(row, true)} onClose={() => setActive(null)} />
                          ) : (
                            <ViewingPanel
                              key={`${row.id}-${active.mode}`}
                              viewing={row}
                              mode={active.mode}
                              onClose={() => setActive(null)}
                              onDone={(message) => {
                                setActive(null);
                                onEdited(message);
                              }}
                            />
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}
