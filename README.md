# WatchLog

Registro dei film visti da un gruppo di amici, con le statistiche per utente e di gruppo.
Oggi si alimenta importando l'export di una chat WhatsApp, che contiene un messaggio per ogni visione.
Per ogni film cerca i metadati su TMDB (durata, generi, regista) e salva la visione per l'utente che l'ha scritta.
Un bot Discord registra le visioni scritte in un canale e risponde al comando `/stats` con le statistiche.
Una pagina web, pensata per la rete locale, mostra statistiche ed elenco delle visioni e permette di inserirne una, importare un export della chat, correggerne data e film, annullarla e darle un voto.

Tutti i comandi si lanciano con `watchlog` e hanno l'opzione `--help`, per esempio `watchlog stats --help`.

## Installazione

Serve Python 3.12 o superiore.

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Negli esempi qui sotto `watchlog` sta per `.venv/bin/watchlog`, oppure per `watchlog` dopo `source .venv/bin/activate`.

## Configurazione

I file con i dati reali sono ignorati da git: stanno in `local/`, `data/` e `config/`.

| Cosa | Dove | Note |
|---|---|---|
| Chiave TMDB | `local/tmdb_api_key`, oppure variabile `TMDB_API_KEY` | Va bene la chiave API v3 (32 caratteri) o il token di lettura (stringa lunga che inizia con `eyJ`). Si ottengono gratis su themoviedb.org, nelle impostazioni del profilo, sezione API. Serve a import, bot e sito. |
| Export della chat | `local/chat.txt` | Si ottiene con la funzione "Esporta chat" di WhatsApp, senza media. Vanno bene i formati Android e iPhone, con l'ora a 24 o a 12 ore (AM/PM) e la data d'invio giorno-mese o mese-giorno: l'ordine si deduce dal file. |
| Utenti | `config/users.yaml` | Parti da `config/users.example.yaml`. Serve a import, bot e sito. |
| Correzioni dei film | `config/corrections.yaml` | Facoltativo. Parti da `config/corrections.example.yaml`. Serve a import e sito. |
| Database | `data/watchlog.sqlite` | Creato dal primo import. |
| Token del bot Discord | `local/discord_token`, oppure variabile `DISCORD_TOKEN` | Solo per il comando `bot`. |
| Server, canali e super user Discord | `config/discord.yaml` | Solo per il comando `bot`. Parti da `config/discord.example.yaml`. |

Per il bot Discord: la guida per creare l'app e il token è in [docs/discord-app.md](docs/discord-app.md), quella per installarlo con la pagina web sul Raspberry Pi in [docs/deploy-raspberry.md](docs/deploy-raspberry.md).

Esempio di `config/users.yaml`:

```yaml
users:
  - name: mario                # nome interno, a tua scelta
    whatsapp: "Mario Rossi"    # identico al nome nell'export della chat
    discord_id: 123456789012345678   # facoltativo, si aggiunge quando l'utente si iscrive a Discord
  - name: franco
    whatsapp: "Franco Rossi"
```

Il campo facoltativo `aliases` elenca altri nomi della stessa persona nella chat. Serve soprattutto a chi esporta: nel suo export i suoi messaggi compaiono come "Tu", mentre in quello di un altro telefono hanno il suo nome.
L'importazione riconosce un messaggio già importato dal nome principale (`whatsapp`), dal minuto d'invio e dal film: alias e secondi non contano, quindi riesportare la chat da un altro telefono non duplica nulla.

## Formato dei messaggi

Ogni visione è un messaggio come questo:

```
05/07/2026 - Maledetto il giorno che t'ho incontrato (1992)
05/07/2026 - Heat (1995) [4.5]
```

- La **data** è quella in cui hai visto il film, non quella in cui hai scritto il messaggio.
- L'**anno** tra parentesi è obbligatorio: serve a distinguere i film con lo stesso titolo.
- Il **voto** tra parentesi quadre è facoltativo: da 0,5 a 5, a passi di 0,5, con punto o virgola.
- Se la data manca, o è sbagliata (`0000`, `31/02/2026`, `05/07/26`), si usa la data d'invio del messaggio. Quando era sbagliata, la riga compare tra le anomalie.
- Un titolo spezzato su due righe viene riunito, e un trattino dentro il titolo non dà problemi.
- Le righe che non sono visioni (conversazione, messaggi di sistema, messaggi cancellati) vengono ignorate, oppure segnalate come anomalie.

## Comandi

### `parse`: leggere la chat, senza rete né database

Utile per controllare cosa capisce il parser prima di importare.

```
watchlog parse local/chat.txt
```

Stampa una riga per ogni visione (data di visione, autore, titolo e anno), poi le eventuali anomalie e un riepilogo con il numero di visualizzazioni e di anomalie.
Accanto alla data, tra parentesi, c'è la sua provenienza: `body` se viene dal messaggio, `sent_at` se è il ripiego sulla data d'invio.

### `resolve`: cercare un film su TMDB

```
watchlog resolve "Roofman (2026)"
watchlog resolve "In the Lost Landa (2025)"
```

L'esito può essere:
- `resolved`: un solo film convincente. L'anno può differire di uno, perché l'uscita italiana è spesso in un anno diverso da quella originale.
- `ambiguous`: più candidati, o uno solo ma poco simile. Vengono elencati con il loro id.
- `not_found`: nessun candidato. Di solito c'è un refuso, perché la ricerca di TMDB non tollera errori nel titolo.

`resolve-chat local/chat.txt` fa lo stesso per tutti i film distinti di un export e stampa un riepilogo.

### `import`: salvare le visioni nel database

Prima simula, poi importa davvero.

```
watchlog import local/chat.txt --dry-run
watchlog import local/chat.txt
```

Il dry-run esegue lo stesso codice dell'import su una copia del database in memoria: non scrive nulla su disco, ma interroga TMDB.
Il report riporta le visualizzazioni nel file, quelle inserite, quelle già presenti e i film nuovi.
Può inoltre contenere queste sezioni:
- **Utenti non mappati**: aggiungili a `config/users.yaml`.
- **Film da risolvere**: vedi più sotto, "Compilare `corrections.yaml`".
- **Probabili doppioni**: righe non inserite perché lo stesso utente ha già una visione dello stesso film nello stesso giorno. Di solito è un messaggio modificato dopo l'import, che nell'export ha un testo o un minuto diverso. Vale anche per una visione registrata dal bot. Se è davvero una seconda visione nello stesso giorno, aggiungila dal bot, che chiede conferma.
- **Date sospette**: righe con la data del messaggio più di 31 giorni prima dell'invio, o dopo. Di solito è un refuso nell'anno. Le righe vengono importate lo stesso.
- **Anomalie del parser**: righe che non sono visioni, o con la data sbagliata.

Opzioni: `--db`, `--users` e `--corrections` cambiano i percorsi predefiniti (`data/watchlog.sqlite`, `config/users.yaml`, `config/corrections.yaml`).
Lo stesso import si può lanciare dalla pagina web, scegliendo se analizzare l'export o importarlo (vedi la sezione `api`).

Cose da sapere:
- **Si può rilanciare in sicurezza.** Le righe già importate vengono riconosciute e non duplicate, e non fanno più chiamate a TMDB.
- **Le visioni sono atomiche.** Se TMDB fallisce durante il piano, nessuna visione viene salvata; gli utenti presenti in `users.yaml` possono essere già stati allineati.
- **Un messaggio modificato dopo l'import** e poi riesportato non è riconosciuto dalla chiave, perché l'export non ha un identificativo del messaggio. Se il film e il giorno sono gli stessi, finisce tra i probabili doppioni e non viene aggiunto; se l'hai cambiato (film o giorno), è una visione nuova e quella vecchia resta.
- **Le righe già importate non si aggiornano.** Se correggi una data nella chat e rilanci l'import, il database non cambia. Finché il database deriva solo dalla chat, la strada più semplice è fare una copia di `data/watchlog.sqlite`, cancellarlo e reimportare.

### `stats`: le statistiche

```
watchlog stats                                              # tutto il gruppo
watchlog stats --user franco                                # un utente (nome interno)
watchlog stats --dal 01/08/2026 --al 31/08/2026             # un periodo, estremi inclusi
watchlog stats --user franco --dal 01/08/2026               # le opzioni si combinano
watchlog stats --dal 2026 --al 2026                         # tutto il 2026 (anche mm/aaaa: un mese intero)
watchlog stats --dettaglio gusti --dettaglio tempo          # solo alcuni gruppi di statistiche (vedi sotto)
```

Il periodo si applica alla data di visione ed è valido per ogni numero del report.

Il report completo contiene i totali (visualizzazioni, film distinti, rivisioni, tempo totale, durata media, film più lungo e più corto, serie consecutiva più lunga, voto medio), i generi e i registi più visti, i decenni di uscita, le visualizzazioni e le ore per mese, i giorni della settimana e i giorni con più film.
Per il gruppo si aggiungono la classifica degli utenti, i film più visti e quelli visti da tutti.

Le statistiche sono in gruppi con un nome, e `--dettaglio` (ripetibile) sceglie quali mostrare oltre al riepilogo:

| Dettaglio | Contenuto |
|---|---|
| `base` | il riepilogo, sempre in testa: visualizzazioni, film distinti, rivisioni, tempo totale, serie consecutiva più lunga, voto medio |
| `durata` | durata media, film più lungo e più corto |
| `gusti` | generi, registi, decenni di uscita |
| `tempo` | visualizzazioni per mese, giorni della settimana, giorni con più film, record di film visti in un giorno, una settimana, un mese e un anno |
| `rivisti` | film rivisti più volte |
| `classifiche` | classifica degli utenti, film più visti, film visti da tutti (solo per il gruppo) |
| `tutto` | il report completo |

Da riga di comando, senza `--dettaglio` il report è completo. Il bot invece mostra solo il riepilogo, per non intasare il canale.
Cosa significano i numeri:
- **Rivisioni**: visioni di un film che lo *stesso utente* aveva già visto. Due utenti che vedono lo stesso film non contano.
- **Serie consecutiva**: giorni di calendario di fila con almeno una visione. Più visioni nello stesso giorno contano una volta. Per il gruppo conta qualunque utente.
- **Record**: il giorno, la settimana (da lunedì a domenica), il mese e l'anno con più visioni, con il periodo in cui è successo; a parità vale il primo. Contano le visioni, quindi una rivisione conta. Per il gruppo contano tutti gli utenti.
- **Giorni della settimana** e **mesi**: usano la data di visione scritta in chat.
- **Tempo e durata media**: le visioni di film senza durata su TMDB non entrano nel conto, e il report lo dice.
- **Voto medio**: considera solo le visioni votate. Lo storico di WhatsApp non ha voti, quindi compare quando ci saranno.
- **Film visti da tutti**: compare solo se gli utenti con visioni sono almeno due, e conta chi ha almeno una visione nel periodo scelto.

### `bot`: il bot Discord

```
watchlog bot
```

Collega il bot al server e resta in ascolto finché non lo fermi con Ctrl+C.
Serve il token in `local/discord_token` e `config/discord.yaml` con gli ID del server, del canale delle statistiche e, per l'inserimento, del canale delle visioni.
L'inserimento usa anche la chiave TMDB: se manca la chiave, o manca `input_channel_id`, il bot parte lo stesso e disattiva solo l'inserimento.
Opzioni: `--db`, `--discord-config` e `--users` cambiano i percorsi predefiniti.
All'avvio il bot applica `config/users.yaml` al database: i nomi interni e i `discord_id` modificati nel file diventano effettivi riavviando il bot, senza rifare l'import.
I nomi mostrati nel completamento del parametro `utente` sono i nomi interni di `users.yaml`, quindi per usare i nomi di Discord basta scriverli lì.

Nel canale delle visioni si scrive un film per messaggio, nello stesso formato della chat WhatsApp: `05/07/2026 - Heat (1995)`, con voto facoltativo `[4.5]`.
La data può mancare: si usa quella del messaggio. L'utente che scrive deve avere il `discord_id` in `config/users.yaml`.
Il bot risponde così:
- ✅ e un messaggio con ciò che ha salvato, indicando la data usata.
- Dei bottoni, se il film è ambiguo o poco sicuro: può scegliere solo chi ha scritto, entro 3 minuti. «Nessuno di questi» annulla.
- Due bottoni di conferma, se hai già registrato lo stesso film nello stesso giorno.
- ❌ e un messaggio, se non trova il film o il voto non è valido.
- ❓, senza testo, se il messaggio non ha il formato di una visione: nel canale si può anche chiacchierare.
Un messaggio modificato o cancellato dopo la registrazione non cambia nulla.

Nel canale delle statistiche si usa il comando `/stats`, con questi parametri facoltativi:
- `utente`: il nome interno di un utente, con completamento automatico. Senza, il report è tuo: il bot ti riconosce dal `discord_id` in `config/users.yaml`, e se non c'è risponde, solo a te, di aggiungerlo. Per il gruppo intero scrivi `gruppo`, che compare in cima al completamento. Per questo `gruppo` non si può usare come nome in `users.yaml`.
- `periodo`: una scorciatoia tra oggi, questa settimana (da lunedì a domenica), questo mese e quest'anno.
- `dal` e `al`: il periodo, estremi inclusi, come `gg/mm/aaaa`, `mm/aaaa` o `aaaa`. Un mese o un anno senza giorno vale dal suo primo giorno in `dal` e fino al suo ultimo in `al`: `dal:07/2026 al:07/2026` è tutto luglio, `dal:2026 al:2026` tutto il 2026. Non si combinano con `periodo`: il bot lo segnala.
- `dettaglio`: quale gruppo di statistiche aggiungere al riepilogo, da un elenco (durata, gusti, tempo, rivisti, classifiche, tutto). Senza, solo il riepilogo. Se ne sceglie uno per comando; `tutto` dà il report completo. Le classifiche esistono solo per il gruppo.

I contenuti sono quelli del comando `stats`, in messaggi da blocco di codice (se il report è lungo arriva in più messaggi).

Sempre nel canale delle statistiche, `/visioni` mostra l'elenco delle singole visioni, dalla più recente.
Ha gli stessi parametri facoltativi di `/stats` (`utente`, `periodo`, `dal` e `al`) e se ne aggiunge uno:
- `titolo`: solo i film il cui titolo contiene quel testo, senza badare a maiuscole e accenti; vale anche per il titolo originale.

Ogni riga inizia con `ID`, l'identificativo della visione, seguito da data, utente (se l'elenco è di `gruppo`), titolo, anno e voto.
L'ID è quello da usare in `/annulla`, `/voto` e `/modifica`; non cambia con i filtri.
Le righe sono 20 per pagina: con più visioni compaiono i bottoni «Precedente» e «Successivo», che può usare solo chi ha lanciato il comando.
Le visioni annullate non compaiono.

In un altro canale il bot risponde, solo a chi ha scritto, indicando il canale giusto.
Gli errori (utente sconosciuto, data non valida) sono visibili solo a chi ha lanciato il comando.

`/annulla numero` annulla una visione: il parametro `numero` è l'ID che compare in `/visioni`.
- Possono annullare l'autore della visione e i super user, indicati come `superusers` (ID Discord) in `config/discord.yaml`.
- Il bot mostra film, data e utente e chiede conferma con due bottoni, solo a chi ha dato il comando.
- Se confermi, scrive nel canale chi ha annullato cosa, così i cambiamenti restano visibili al gruppo.
- L'annullamento è logico: la visione resta nel database ma sparisce da elenco e statistiche. Un comando per ripristinarla non c'è ancora.
- Si usa nel canale delle statistiche o in quello delle visioni, e funziona anche senza la chiave TMDB.

`/voto voto [numero]` dà un voto da 0,5 a 5, a passi di 0,5. Senza `numero` vale per l'ultima visione che hai registrato.
- Possono votare l'autore della visione e i super user.
- Non chiede conferma: per cambiare un voto basta riscriverlo.
- Scrive nel canale chi ha dato quale voto a cosa, e se c'era già un voto mostra il vecchio e il nuovo.
- Si usa negli stessi canali di `/annulla`.
`/modifica numero [data] [film]` cambia la data, il film o entrambi di una visione. Serve almeno uno dei due.
- La data si scrive `gg/mm/aaaa` e non può essere nel futuro. Il film si scrive `Titolo (anno)` e si risolve su TMDB come nell'inserimento: se è ambiguo compaiono i bottoni di scelta. Per cambiare il film serve la chiave TMDB.
- Possono modificare l'autore e i super user. Il voto non cambia: per quello c'è `/voto`.
- Il bot mostra com'era e come diventa e chiede conferma con due bottoni, solo a chi ha dato il comando.
- Rifiuta la modifica se non cambierebbe nulla, o se darebbe una visione uguale a un'altra dello stesso utente (stesso film, stesso giorno).
- Se confermi, scrive nel canale chi ha modificato cosa. Una data cambiata a mano conta come scritta dall'utente, non come ripiego sulla data d'invio.
- Non resta traccia dei valori precedenti, se non nell'annuncio nel canale.
Per ogni token deve girare una sola istanza del bot.

### `api`: la pagina web

```
watchlog api --host 0.0.0.0
```

Avvia l'API sul database e, alla radice, la pagina web: da un altro dispositivo della rete locale si apre `http://<indirizzo-del-computer>:8000`.
Senza `--host` risponde solo dal computer stesso (`127.0.0.1`); `--port` cambia la porta, `--db` il database, `--users` e `--corrections` i file di configurazione.
Inserimento e modifica del film usano la chiave TMDB; l'import legge anche `config/users.yaml` e `config/corrections.yaml`.

- La pagina ha tre sezioni: **Statistiche** (riquadri e grafici), **Visioni** (elenco con ricerca per titolo e azioni) e **Aggiungi** (nuova visione e import della chat).
- In Statistiche e Visioni si sceglie in alto l'utente, o `Gruppo` per tutti, e il periodo: sempre, anno, mese, settimana, oggi o un intervallo di date. Il browser ricorda l'utente scelto.
- Le date si mostrano `gg/mm/aaaa`; l'API le vuole e le restituisce in formato ISO (`aaaa-mm-gg`).
- **Visioni**: ogni riga ha due numeri. `#` è la posizione nell'elenco filtrato (`1` = la più vecchia); `ID` è l'identificativo fisso della visione, lo stesso che compare in `/visioni` ed è quello da usare in `/modifica` e `/annulla`.
  I pulsanti **Modifica**, **Voto** e **Annulla** aprono un pannello sotto la riga: si cambiano data e film (con i candidati di TMDB se il titolo è ambiguo), si dà un voto da 0,5 a 5, oppure si annulla. L'annullamento è logico: la visione sparisce da elenco e statistiche e non si può ripristinare dalla pagina.
  Il pulsante **Copia** copia negli appunti la riga nel formato della chat (`gg/mm/aaaa - Titolo (anno) [voto]`), pronta da incollare nel gruppo o da reimportare; se gli appunti non sono disponibili (per esempio su `http://`), mostra lo stesso testo già selezionato, da copiare a mano.
- **Aggiungi → Nuova visione**: l'autore è l'utente scelto in alto; con `Gruppo` il form chiede di sceglierne uno. Il film si scrive come in chat, `Titolo (anno)`; la data vuota vale oggi; il voto è facoltativo.
  Se TMDB è incerto, il form mostra i candidati; se lo stesso utente ha già visto quel film nello stesso giorno, chiede conferma prima di registrarlo di nuovo.
- **Aggiungi → Importa una chat WhatsApp**: si sceglie il file `.txt` esportato. **Analizza** fa un dry-run senza scrivere, **Importa** registra le visioni nuove. Il report ha gli stessi contenuti della CLI e si può copiare. L'import è idempotente, quindi si può rilanciare; la prima volta può richiedere qualche minuto perché interroga TMDB per ogni film nuovo. Utenti e correzioni si modificano nei file, non dalla pagina.
- L'API è descritta in `http://<indirizzo>:8000/docs`: `GET /api/users`, `GET /api/stats` e `GET /api/viewings`, con i filtri facoltativi `user`, `since`, `until` (e `title` per le visioni). Senza `user` valgono i dati di tutti.
  Le scritture sono `POST /api/viewings` (una visione), `PATCH /api/viewings/{id}` (data e film), `DELETE /api/viewings/{id}` (annullamento logico), `PUT /api/viewings/{id}/rating` (voto) e `POST /api/import` (testo dell'export, con `?dry_run=true` per la sola analisi).
  Le modifiche rispondono `409` con `status`, `message` e, se il film è ambiguo, `candidates` da ripresentare con `tmdb_id`.

**Attenzione:** non c'è login. Chiunque raggiunga la pagina sulla rete locale può leggere, inserire, importare, modificare, annullare e votare qualsiasi visione.
Le azioni della pagina non hanno un autore e non vengono annunciate nel canale Discord.
Non pubblicare la porta `8000` su Internet; se serve l'accesso da fuori, metti davanti un proxy con autenticazione.

La pagina è un progetto a parte in `web/` (React, Vite e TypeScript) e va compilata una volta, con Node.js 20 o superiore:

```
cd web
npm install
npm run build
```

Il risultato finisce in `web/dist`, che `watchlog api` serve da solo (`--web` per un'altra cartella).
Per lavorare sulla pagina, con `watchlog api` avviato, `npm run dev` la serve con il ricaricamento automatico e passa le chiamate `/api` all'API.
Nell'immagine Docker la pagina si compila da sola: in `docker-compose.yml` il servizio `api` gira accanto al bot, sullo stesso database, e monta `config/` e la chiave TMDB perché inserimento e import ne hanno bisogno.

## Flusso di lavoro consigliato

1. Esporta la chat e mettila in `local/chat.txt`.
2. Compila `config/users.yaml` con un utente per ogni nome della chat.
3. Lancia `watchlog import local/chat.txt --dry-run` e leggi il report.
4. Aggiungi gli utenti mancanti e compila `config/corrections.yaml` (vedi sotto). Ripeti dal punto 3 finché il report non ha più sezioni da sistemare.
5. Lancia `watchlog import local/chat.txt` e poi `watchlog stats`.
6. Per aggiornare lo storico, esporta di nuovo la chat e rilancia l'import: verranno aggiunte solo le visioni nuove.
7. Dalla pagina web (`watchlog api`) puoi anche inserire una visione, importare un export, correggerne una, annullarla o darle un voto senza usare la riga di comando.

### Compilare `corrections.yaml`

Il file associa un titolo, scritto come in chat, al film giusto di TMDB.
Ogni voce ha `title` e `year` (come nella riga della chat, senza badare a maiuscole e punteggiatura) e `tmdb_id`.

```yaml
corrections:
  - {title: "Il Sesto Senso", year: 1999, tmdb_id: 745}  # The Sixth Sense - Il sesto senso (1999)
  - {title: "Man in Black", year: 1997, tmdb_id: 607}    # Men in Black (1997)
```

Il report dell'import ti suggerisce già le righe, in tre forme:
- **Riga attiva con id**: c'era un solo candidato. Controlla il titolo nel commento: se è sbagliato, cancella la riga.
- **Riga commentata con `???` e un elenco "scegli"**: più candidati con lo stesso titolo e anno. Scegli l'id (regista e durata si vedono sulla scheda TMDB), poi togli il `#` e sostituisci `???`.
- **Riga commentata con "non trovato su TMDB"**: cerca il film su themoviedb.org. L'id è il numero nell'URL, per esempio `.../movie/438631-dune` dà `438631`. Controlla che anno e film siano quelli giusti.

## Risoluzione dei problemi

| Messaggio | Cosa fare |
|---|---|
| `Chiave TMDB mancante` | Salva la chiave in `local/tmdb_api_key` o in `TMDB_API_KEY`. |
| `chiave TMDB non valida` | Controlla di averla copiata per intero. Il token di lettura è molto lungo. |
| `TMDB ha risposto 429` | Troppe richieste ravvicinate. Aspetta qualche secondo e rilancia: le visioni non restano a metà. |
| `File non trovato: config/users.yaml` | Crealo con il comando `cp` che il messaggio suggerisce. Nel container `api` controlla che `config/` sia montato. |
| `Database non trovato` | Lancia prima un import vero: il dry-run non crea il database. |
| Dalla pagina, `Chiave TMDB mancante` o `File non trovato` | Nel container `api` manca un mount o un file. Controlla `docker-compose.yml` e che `local/tmdb_api_key` e `config/users.yaml` esistano. |
| La pagina dice `API non raggiungibile` | `watchlog api` non è avviato, oppure il container `api` non è in esecuzione. |
| Dalla pagina, `Non esiste la visione ID` o `è già stata annullata` | L'elenco è vecchio: un altro dispositivo l'ha appena cambiata. Ricarica la pagina. |
| Dalla pagina, `C'è già una visione … dello stesso film in quel giorno` | La modifica creerebbe un doppione: cambia la data o il film. |
| Un film finisce sempre tra quelli da risolvere | Aggiungi una voce a `config/corrections.yaml`. |

## Test

```
.venv/bin/pytest
```

I test non usano la rete: TMDB è simulato.

Quelli della pagina web (date, periodi, assi dei grafici, messaggi di errore dell'API, corpo della modifica) si lanciano da `web/` con `npm test`.
Il campione `tests/fixtures/sample_chat.txt` contiene nomi di fantasia ed è usato dai test.
