# Serie TV — Stagioni completate

**Stato:** da implementare (rimandata, fuori dall'MVP delle serie TV)
**Ambito:** statistiche delle serie TV (API + pagina web)
**Contesto:** introdotta la gestione delle serie TV per episodi; questa voce aggiunge
un dato che l'MVP non copre.

## Obiettivo

Nelle statistiche delle serie mostrare quante **stagioni complete** ha visto un utente
(o il gruppo intero), oltre a episodi, ore e serie distinte.

Una stagione è "completa" quando tutti i suoi episodi risultano visti.

## Requisiti

- Definire una stagione come `(serie, numero stagione)`, escludendo:
  - gli speciali (stagione `0`);
  - gli episodi senza numero (`episode_number` null, tipico di speciali e doppioni).
- Per l'utente: una stagione è completa se il numero di **episodi distinti** registrati
  per quella `(serie, stagione)` è pari al totale episodi della stagione.
- Per il gruppo: idem, contando l'**unione** degli episodi distinti visti da tutti gli
  utenti.
- Mostrare almeno:
  - il totale `Stagioni completate: N`;
  - un dettaglio per serie del tipo `Breaking Bad: 3/5 stagioni` (da confermare il formato).
- Rispettare i filtri esistenti (utente e periodo): una stagione completa conta solo se
  gli episodi rientrano nel periodo scelto, come per il resto delle statistiche.

## Note tecniche

- Servono i **totali episodi per stagione** da TMDB. `/tv/{id}` espone già l'array
  `seasons` con `season_number` e `episode_count`, quindi conviene:
  - introdurre una tabella `season(series_id, season_number, episode_count)` (oggi
    assente nell'MVP), popolata da `series_details`;
  - in alternativa, ricavare i totali da `/tv/{id}/season/{n}` (l'elenco completo degli
    episodi), già usato per runtime e titoli.
- Attenzione alle **stagioni in corso**: `episode_count` cresce con l'uscita di nuovi
  episodi. Ri-fetchare i dettagli della serie aggiorna i totali, quindi una stagione
  prima "completa" può tornare incompleta. Va documentato come comportamento atteso.
- Gli episodi contati sono quelli in `episode_viewing` con `deleted_at IS NULL`
  (le visioni annullate non contano), come per il resto delle statistiche.
- "Episodi distinti" significa `COUNT(DISTINCT episode_id)`, così una rivisione dello
  stesso episodio non altera il conteggio di completamento.

## Criteri di accettazione

- Le statistiche serie mostrano `Stagioni completate` per utente e per gruppo.
- Una stagione conta come completa solo con tutti gli episodi visti (speciali esclusi).
- I filtri utente/periodo si applicano correttamente.
- Il dato è coperto da test (con TMDB simulato, come il resto della suite).

## Fuori scope

- Distinzione tra "stagione in corso" e "terminata" come stato mostrato all'utente
  (per ora il conteggio si basa solo su `episode_count` corrente).
- Completamento di una **serie intera** come metrica separata (eventuale follow-up).
