# Flight Tracker Weekend

Applicazione Python per monitorare tariffe Google Flights tramite SerpApi, concentrandosi sui viaggi con partenza il sabato e rientro la domenica seguente. Registra ogni rilevazione in SQLite e invia un messaggio Telegram quando il prezzo e` sotto la soglia configurata e inferiore all'ultimo prezzo notificato per lo stesso weekend.

## Struttura

```text
Flight-tracker/
|-- config.py
|-- database.py
|-- flight_tracker.py
|-- main.py
|-- notifier.py
|-- requirements.txt
|-- .env.example
|-- Dockerfile
|-- tests/
|   `-- test_tracker.py
`-- data/                 (creata automaticamente; database SQLite)
```

## Installazione guidata su Windows

Apri PowerShell nella cartella del repository (`Flight-tracker`). Verifica che Python sia disponibile:

```powershell
python --version
```

Deve essere almeno Python 3.11. Se il comando non viene riconosciuto, riapri PowerShell dopo l'installazione di Python o installa Python 3.11+ da [python.org](https://www.python.org/downloads/). Nel programma di installazione abilita l'aggiunta di Python al PATH.

Crea l'ambiente virtuale e installa le dipendenze del progetto:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Usare `.venv\Scripts\python.exe` evita di dover attivare l'ambiente e non richiede modifiche alla Execution Policy di PowerShell. Crea il file di configurazione locale e aprilo:

```powershell
Copy-Item .env.example .env
notepad .env
```

Non aggiungere mai `.env` a Git: contiene chiavi e token privati.

### 1. Crea una chiave SerpApi

1. Crea un account su [SerpApi](https://serpapi.com/) e accedi alla dashboard.
2. Copia la chiave privata dalla pagina [Manage API Key](https://serpapi.com/manage-api-key).
3. Incollala in `.env` accanto a `SERPAPI_KEY=`.
4. Verifica nella dashboard i crediti disponibili: ogni richiesta di ricerca consuma i crediti previsti dal tuo piano.

Non inviare la chiave in chat, screenshot o repository pubblici. Non e` necessaria per i test unitari.

### 2. Crea il bot Telegram da zero

Un bot Telegram si crea tramite l'account ufficiale **@BotFather**. Il bot qui serve a spedire gli alert al tuo account; non occorre programmare una seconda applicazione o condividere il token con noi.

1. Installa/apri Telegram e accedi al tuo account.
2. Cerca **@BotFather** verificando che sia l'account ufficiale verificato, apri la chat e premi **Avvia**.
3. Invia `/newbot`.
4. Scegli un nome visualizzato, per esempio `Flight Weekend Alerts`.
5. Scegli uno username univoco che termini con `bot`, per esempio `mio_nome_flight_bot`.
6. BotFather rispondera` con il token HTTP API. Copialo e custodiscilo come una password: chi lo possiede puo` controllare il bot. Incollalo solo nel tuo `.env`, dopo `TELEGRAM_BOT_TOKEN=`.
7. Apri la chat con il nuovo bot tramite il link/username che BotFather ha restituito e premi **Avvia** (oppure invia `/start`). Questo passaggio e` necessario: un bot non puo` iniziare una chat privata con te.

Per ottenere il tuo **chat ID** in PowerShell, usa la stessa finestra in cui hai accesso al token. Il token verra` richiesto senza inserirlo direttamente nella riga di comando:

```powershell
$token = Read-Host "Incolla il token BotFather"
$updates = Invoke-RestMethod -Uri "https://api.telegram.org/bot$token/getUpdates"
$updates.result | ForEach-Object {
    if ($_.message) {
        [pscustomobject]@{
            ChatId = $_.message.chat.id
            Nome   = $_.message.chat.first_name
            Testo  = $_.message.text
        }
    }
}
```

Se non appare alcun risultato, torna nella chat col bot, invia `/start` o un altro messaggio e ripeti il comando. Copia il valore `ChatId` del tuo messaggio e inseriscilo in `.env` accanto a `TELEGRAM_CHAT_ID=`. Per una chat privata e` normalmente un numero positivo. Tieni sia token che chat ID fuori da Git e non incollarli in questa conversazione.

Puoi verificare subito che Telegram accetti il messaggio, senza eseguire una ricerca SerpApi:

```powershell
$chatId = Read-Host "Incolla il tuo chat ID"
$body = @{ chat_id = $chatId; text = "Test del bot Flight Tracker riuscito." } | ConvertTo-Json
Invoke-RestMethod -Method Post `
    -Uri "https://api.telegram.org/bot$token/sendMessage" `
    -ContentType "application/json" `
    -Body $body
```

Se la risposta contiene `ok : True` e ricevi il messaggio in Telegram, il bot e` pronto.

### 3. Configura tratta e comportamento

Nel file `.env` imposta almeno:

```dotenv
SERPAPI_KEY=la_tua_chiave_serpapi
DEPARTURE_ID=BRI
ARRIVAL_ID=MIL
MAX_PRICE_EUR=150
MONTHS_AHEAD=1
TELEGRAM_BOT_TOKEN=il_token_del_tuo_bot
TELEGRAM_CHAT_ID=il_tuo_chat_id
```

Usa codici aeroporto IATA validi per la tua tratta. `MONTHS_AHEAD=1` limita il primo esperimento a poche date e a meno richieste; poi puoi aumentarlo, fino a 24 mesi. Con il valore predefinito `SEARCH_MODE=combine_one_way` vengono effettuate due richieste SerpApi per weekend (andata e ritorno separati), e si sommano le tariffe minime. Possono essere compagnie diverse e i prezzi non garantiscono l'acquisto come singolo biglietto.

Altre opzioni di `.env`:

- `MAX_PRICE_EUR`: prezzo massimo in EUR; vuoto per non applicare una soglia.
- `EXCLUDED_DATES`: date da saltare, separate da virgole e nel formato `YYYY-MM-DD`.
- `EXCLUDED_MONTHS`: mesi da saltare, separati da virgole e nel formato `YYYY-MM`.
- `SEARCH_MODE=round_trip`: ricerca andata/ritorno con SerpApi e secondo passaggio `departure_token` per i dettagli del ritorno; puo` comportare due richieste per weekend.
- `STOPS=any`: nessun filtro scali. `STOPS=direct` richiede voli diretti; `2` consente fino a uno scalo; `3` fino a due.
- `OUTBOUND_BEFORE=10:00`: facoltativo, ora massima di partenza il sabato (ora locale).
- `RETURN_AFTER=16:00`: facoltativo, ora minima di partenza la domenica (ora locale).
- `REQUEST_INTERVAL_SECONDS=1`: pausa fra richieste; `REQUEST_TIMEOUT_SECONDS=30`: timeout HTTP.
- `DATABASE_PATH=data/flights.sqlite3`: posizione del database locale.

Le date coprono da oggi fino al limite di mesi di calendario impostato, senza includere la data limite; vengono considerate solo coppie sabato-domenica. Le esclusioni si applicano se e` escluso uno dei due giorni o il mese di uno dei due giorni.

## Test e primo avvio

I test non chiamano SerpApi o Telegram:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Controlla la CLI e il report (anche prima di configurare le API):

```powershell
.\.venv\Scripts\python.exe main.py --help
.\.venv\Scripts\python.exe main.py --report
```

Ogni scansione aggiorna automaticamente `data\flights.csv`, pronto da aprire/importare in Excel. Il CSV contiene tutte le rilevazioni dello storico SQLite, una riga per rilevazione, ordinate per weekend e prezzo. Include date in formato italiano, compagnie, orari, prezzo in EUR e link al volo; usa UTF-8 con BOM, separatore `;` e decimale `,` per facilitare l'apertura in Excel con impostazioni italiane.

Puoi rigenerare/esportare lo storico senza chiamare SerpApi oppure scegliere un percorso:

```powershell
.\.venv\Scripts\python.exe main.py --export-csv
.\.venv\Scripts\python.exe main.py --export-csv C:\Users\utente\Desktop\voli.csv
```

Il comando `--csv FILE` rimane disponibile per esportare solo la classifica dei dieci weekend piu` economici.

Quando hai aggiunto chiave SerpApi e configurazione Telegram a `.env`, avvia una ricerca reale:

```powershell
.\.venv\Scripts\python.exe main.py
```

Questa operazione usa crediti SerpApi, aggiorna `data\flights.csv` e inviera` un alert solo se trova un prezzo sotto soglia e piu` basso dell'ultimo alert per quel weekend. Per il primo test tieni `MONTHS_AHEAD=1` e verifica il numero di richieste/crediti nella dashboard SerpApi. Le opzioni sono persistite in SQLite; il comando report stampa i dieci weekend piu` economici finora:

```powershell
.\.venv\Scripts\python.exe main.py --report
.\.venv\Scripts\python.exe main.py --csv weekend-piu-economici.csv
```

La tabella alert viene aggiornata solo dopo un invio Telegram riuscito. Gli errori di rete/API su una data vengono registrati nel log e la scansione prosegue con il weekend seguente.

## Pianificazione automatica

Il programma esegue una scansione e termina: va pianificato con un trigger giornaliero (o con la frequenza desiderata).

### Windows - Utilita` di pianificazione

1. Apri **Utilita` di pianificazione** dal menu Start e seleziona **Crea attivita`**.
2. In **Trigger**, aggiungi un trigger giornaliero e scegli l'ora.
3. In **Azioni**, crea un'azione **Avvio programma**:
   - Programma: `C:\percorso\Flight-tracker\.venv\Scripts\python.exe`
   - Argomenti: `main.py`
   - Avvia in: `C:\percorso\Flight-tracker`
4. Sostituisci i percorsi d'esempio con il percorso reale del repository. Il campo **Avvia in** e` importante affinche` `.env` e il database siano trovati.
5. Salva e usa **Esegui** per provare l'attivita`. Controlla la scheda **Cronologia** e il database/report in caso di problemi.

### Linux/macOS - cron

Crea un ambiente virtuale e installa le dipendenze come sopra, poi modifica la crontab con `crontab -e`. Esempio: ogni giorno alle 07:00:

```cron
0 7 * * * cd /percorso/Flight-tracker && /percorso/Flight-tracker/.venv/bin/python main.py >> /percorso/Flight-tracker/tracker.log 2>&1
```

Usa percorsi assoluti. Pianifica gli avvii abbastanza distanti da evitare scansioni sovrapposte.

### Docker

Con Docker installato, dalla cartella del progetto:

```powershell
docker build -t flight-tracker .
docker run --rm --env-file .env -v flight-data:/app/data flight-tracker
```

Il container esegue una scansione e termina; pianifica `docker run` da uno scheduler esterno. Il volume `flight-data` conserva SQLite tra le esecuzioni. Non includere `.env` nell'immagine o nel repository.

## Sicurezza

Non pubblicare `.env`, il token Telegram o la chiave SerpApi. `.env` e il database locale sono esclusi da Git tramite `.gitignore`. Se un token viene esposto, revocalo/reimpostalo tramite BotFather (Telegram) o la dashboard SerpApi.
