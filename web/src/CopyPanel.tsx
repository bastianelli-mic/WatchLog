import { useEffect, useRef } from "react";
import type { Viewing } from "./api";
import { chatLine } from "./chatText";

/** Ripiego quando gli appunti non sono disponibili: il testo già selezionato, pronto da copiare a mano. */
export function CopyPanel({
  viewing,
  onRetry,
  onClose,
}: {
  viewing: Viewing;
  onRetry: () => void;
  onClose: () => void;
}) {
  const fieldRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fieldRef.current?.select();
  }, []);

  return (
    <div className="viewing-panel">
      <div className="panel-head">
        <span className="muted">Copia il testo della visione</span>
      </div>
      <div className="form">
        <label className="field">
          <span>Testo</span>
          <input
            ref={fieldRef}
            type="text"
            readOnly
            value={chatLine(viewing)}
            onFocus={(event) => event.currentTarget.select()}
          />
        </label>
        <p className="form-notice">Seleziona il testo e copialo con Ctrl+C (o il menu contestuale).</p>
        <div className="form-actions">
          <button type="button" className="button primary" onClick={onRetry}>
            Copia
          </button>
          <button type="button" className="button" onClick={onClose}>
            Chiudi
          </button>
        </div>
      </div>
    </div>
  );
}
