# AgentAiNewsReddit 📈🧠

Dashboard che legge le **news finanziarie** da più fonti, le passa a un **panel di agenti AI**
(via OpenRouter) che stimano **rialzo / ribasso / neutro** per indici, materie prime, cripto e
azioni italiane, e poi **verifica le previsioni sui prezzi reali**.

> ⚠️ **Strumento a scopo di studio.** Le previsioni sono generate da modelli linguistici e
> **NON costituiscono consulenza finanziaria**. Nessuna garanzia di accuratezza.

Python con la **sola libreria standard** (nessun `pip install`) + una dashboard web.

## Come funziona

1. **Prezzi**: scarica le chiusure dell'ultimo anno e aggiorna la pagella delle previsioni passate.
2. **News**: scarica i feed attivi, scarta le notizie più vecchie di 72 ore, mescola e toglie i doppioni.
3. **Estrattore**: un agente sceglie le notizie rilevanti e riassume il contesto.
4. **Panel**: ogni agente riceve notizie con data e riassunto, più l'andamento a 1, 5 e 20 sedute,
   e vota ogni asset con una confidenza.
5. **Consenso**: media di direzione × confidenza su tutto il panel. 100% vuol dire tutti
   d'accordo e sicuri; neutrali e agenti senza risposta lo abbassano. Sotto il 15% il verdetto è neutro.
6. **Bias di mercato**: risk-on / risk-off calcolato solo su indici e azioni.
7. **Avvisi**: ogni cambio di consenso viene registrato e, se vuoi, mandato su Telegram.

### Pagella

Conta la **prima analisi di ogni giorno** (UTC), o la prima completa se qualche agente non aveva risposto. Il prezzo di partenza è l'ultimo noto al momento
dell'analisi; il risultato è la chiusura dopo **1 e 5 sedute**. Le previsioni neutre non sono
scommesse e non entrano nella percentuale. La colonna "sempre rialzo" è il termine di paragone:
se gli agenti non la battono, non aggiungono nulla. Sotto le 30 previsioni compare "pochi dati";
inoltre asset simili si muovono insieme, quindi servono comunque molti giorni.

## 🚀 Deploy su Vercel

1. **Importa il repo** su [vercel.com](https://vercel.com).
2. **Database**: installa [Upstash Redis](https://vercel.com/marketplace/upstash/upstash-kv) (piano
   gratuito) e collegalo al progetto. Crea da solo `KV_REST_API_URL` e `KV_REST_API_TOKEN`.
   Senza, l'app funziona ma storico, avvisi e pagella si perdono.
3. In **Settings → Environment Variables** imposta `OPENROUTER_API_KEY`, `ADMIN_PASSWORD` e `CRON_SECRET`.
4. **Ripubblica** (le variabili valgono solo dal deploy successivo), poi premi **▶ Analizza ora**.

L'analisi automatica parte dal lunedì al venerdì fra le 06:00 e le 06:59 UTC (`vercel.json`): il piano
Hobby consente al massimo un'esecuzione al giorno. Le anteprime di Vercel usano dati separati.

## Avvio in locale

```powershell
$env:OPENROUTER_API_KEY="sk-or-v1-..."
python server.py        # oppure doppio click su start.bat
```

Poi apri **http://localhost:8765**. I dati restano nella cartella `data/`, esclusa da Git.
Il server risponde solo a questo computer; con `HOST=0.0.0.0` si vede anche dalla rete, ma
analisi e impostazioni da altri dispositivi richiedono `ADMIN_PASSWORD`.

## Variabili d'ambiente

| Variabile | Significato |
|-----------|-------------|
| `OPENROUTER_API_KEY` | chiave OpenRouter |
| `ADMIN_PASSWORD` | password per analisi e impostazioni. Su Vercel, se manca, queste azioni restano bloccate |
| `CRON_SECRET` | segreto (almeno 16 lettere e numeri) con cui Vercel lancia l'analisi giornaliera |
| `KV_REST_API_URL`, `KV_REST_API_TOKEN` | database Upstash Redis |
| `OPENROUTER_MODEL` | modello principale. Se è gratuito (`:free`) ogni agente parte da un modello diverso; se è a pagamento lo usano tutti |
| `FALLBACK_MODELS` | modelli di riserva, separati da virgola, usati se il principale non risponde o è stato ritirato |
| `MAX_LLM_CALLS_PER_DAY` | tetto giornaliero di chiamate ai modelli (default `45`; un'analisi con 3 agenti ne usa almeno 4) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | facoltative: avvisi su Telegram quando cambia il consenso |
| `LLM_TIMEOUT`, `HTTP_TIMEOUT`, `RUN_BUDGET` | tempi massimi in secondi per chiamata, per fonte e per l'intera analisi |
| `PORT`, `HOST`, `DATA_DIR` | server locale |

## Impostazioni (⚙)

- **Asset**: uno per riga. I più comuni sono riconosciuti; per gli altri scrivi `Nome | SIMBOLO`
  con il simbolo di Yahoo Finance, es. `Amplifon | AMP.MI`.
- **Fonti**: qualsiasi feed RSS/Atom. Reddit non è più incluso: ha chiuso i feed a novembre 2026.
- **Agenti**: lista JSON con `name`, `persona` e, se vuoi, `model`.

## File

```
api/_core.py      analisi: news, modelli, consenso, avvisi
api/_prices.py    prezzi e pagella
api/_store.py     archivio: Upstash Redis oppure file locali
api/_handler.py   rotte e controllo degli accessi
api/*.py          una funzione Vercel per rotta
server.py         server locale con analisi periodica
public/           dashboard
tests/            python -m unittest discover tests
```

## Limiti noti

- I prezzi vengono da un'interfaccia **non ufficiale** di Yahoo Finance, per uso personale: può
  cambiare o limitare le richieste. Se un prezzo manca, quell'asset non entra nella pagella.
- I modelli gratuiti cambiano spesso: se smettono di rispondere aggiorna `FALLBACK_MODELS`.
