# Finanz Cockpit

A private finance, tax and investment dashboard for a household in Thalwil (Canton of Zurich).
It runs in Docker on your own computer, reads your documents there, and asks a local Ollama model
for advice.

> The results are estimates and the model can be wrong. Check important decisions against your
> assessment, your pension fund or a qualified adviser.

## Start

You need Docker Desktop (Windows or macOS) or Docker Engine with Compose (Linux), and
[Ollama](https://ollama.com) on the same computer.

```bash
cd finanz-cockpit
cp .env.example .env
docker compose up -d --build
```

Open <http://localhost:8765> and create your profile. **Load sample data** shows the dashboards
before you upload anything; you can remove it under Settings.

Your partner creates a second profile with their own password on the same screen. To be planned as a
household, you each pick the other under Settings and allow sharing.

To stop: `docker compose stop`. To update after code changes: `docker compose up -d --build`.

## The language model

```bash
ollama pull qwen3.6:35b
ollama pull bge-m3
```

`bge-m3` is optional and improves search inside your documents. Choose the chat model under Settings.

### Which ~35B model

Sizes were checked on ollama.com on 22 December 2026. Speed and answer quality have not been
tested on your hardware.

| Your machine | Model | Notes |
|---|---|---|
| 24 GB or more of GPU memory | `qwen3.6:35b` (Q4, about 23 GB) | Fits mostly on the GPU. |
| 8–16 GB GPU memory and 32 GB or more RAM | `qwen3.6:35b` (Q4) | Ollama splits it between GPU and RAM. Expect slow answers. |
| 48 GB or more of GPU memory or unified memory | `qwen4:35b-a3b` (about 37 GB) | Newer. Needs a recent Ollama. |
| Less than 32 GB RAM | a model of about 14B or smaller | A 35B model will not run well. |

If answers or document reading fail for lack of memory, set `OLLAMA_NUM_CTX=16384` in `.env`.
The app refuses Ollama "cloud" models, because they would send your figures off your computer.

### If the app cannot reach Ollama

- Windows and macOS: the default `http://host.docker.internal:11434` works with Docker Desktop.
- Linux: Ollama listens on `127.0.0.1` only, which a container cannot reach. Start it with
  `OLLAMA_HOST=172.17.0.1` (the Docker bridge address). `0.0.0.0` also works, but then every
  device on your network can use your Ollama.

## Web research with your SearXNG

The advisor and the Portfolio page use your SearXNG container for company news.

1. Run `docker ps` and note the port your SearXNG publishes. Put it in `.env`, for example
   `SEARXNG_URL=http://host.docker.internal:8888`.
2. In SearXNG's `settings.yml`, allow JSON answers, then restart SearXNG:
   ```yaml
   search:
     formats:
       - html
       - json
   ```
3. Run `docker compose up -d`. Settings shows **Reachable** when the app can see it.

Leave `SEARXNG_URL` empty to switch web research off.

## Using it

| Page | What it does |
|---|---|
| Upload | PDF, e-tax statement, screenshot or photo, Word, Excel, TXT, CSV, camt.053, or a ZIP of these. Doubtful values are held for your review, and each import can be undone. |
| My data | Manual entry and corrections. |
| Overview, Cash flow | Net worth, spending by category, next actions, deadlines. |
| Taxes | Federal, canton, Thalwil and church tax, ways to pay less, what-if sliders, withdrawal planning. |
| Portfolio | Holdings, watchlist, price charts with SMA, RSI, MACD and Bollinger bands, portfolio risk, volatility forecast, security research. |
| Retirement & kids | Three-pillar projection, market simulation, saving for children. |
| Insurance | Coverage checklist and the cheapest health franchise. |
| Advisor | Chat with the local model. **What the model sees** shows the exact briefing. |

Good first uploads: Lohnausweis, pension certificate (Vorsorgeausweis), 3a statement, bank export
(camt.053 or CSV), custody account statement, insurance policies.

### Electronic tax statements (e-Steuerauszug)

Upload the PDF or XML your bank provides. The figures come from the barcodes or XML, not from the
language model: securities and balances with their tax value, dividends, interest, securities fees,
loans and the withholding tax to reclaim.

- Use the original file from the bank. A printed and re-scanned copy may not be readable.
- A position you entered or updated after the statement date keeps your figures.
- A security you have since sold stays listed until you delete it under Portfolio.
- Fees count as deductible only where the bank says so or the type is clearly a cost of holding
  (custody, account keeping, tax lists). Trading, advice and all-in fees are listed for you to check.
- Bonds counted in percent keep the statement's value; no market price is applied to them.
- Built against eCH-0196 2.2.0 and tested with made-up statements, not yet with one from a real bank.

### Depot exports (CSV or Excel)

Upload the list of your current positions from e-banking. The app finds the columns by their
headings: a quantity, plus ISIN, Valor number or ticker. Name, currency, purchase price, category and
value in CHF are used when present; bank accounts listed in the same file (by IBAN) become accounts.
Refresh prices looks up the ISIN of a Valor number at SIX, which only knows SIX-listed securities. A list of trades is not accepted, because adding it up could invent
positions. Positions you have since sold stay listed until you delete them under Portfolio.

### ZIP files

A ZIP may hold folders and further ZIPs. Every file becomes its own document; you get a list of
those that could not be read (unsupported type, password, too large). With many files the language
model works through them one at a time, which can take hours on a laptop. Your filed tax return and
assessments are held for review, because they repeat figures from your other documents.

Taxes are calculated by code from the parameters in `backend/app/tax/params.py`, never by the
language model.

### Property

A purchase contract (Kaufvertrag) only yields the price, and waits for your review. Enter your own share,
preferably the tax value from your tax return, and add the mortgage as a debt. Choose **Property abroad**
for real estate outside Switzerland: it counts in your net worth and raises the wealth tax rate, but is not
taxed itself. Rental income or imputed rent from abroad is not modelled.

## Privacy

| What | Where it goes |
|---|---|
| Documents, amounts, names, chat | Stay on this computer (app database and your local Ollama). |
| Tickers, ISINs, Valor numbers, currency pairs, and the name of a security you research | Yahoo Finance, TradingView, SIX |
| Company name or ticker | Your SearXNG, which passes it on to public search engines |

- Settings lists every request the app made. The services above can see your IP address.
- `OFFLINE_MODE=true` in `.env` stops all internet requests. Import prices by CSV instead.
- The app answers only on `127.0.0.1`, so other devices cannot open it.
- **Profile passwords do not encrypt the data on disk.** Anyone with administrator access to this
  computer can read it. Turn on BitLocker (Windows) or FileVault (macOS).
- Building the image downloads software from Docker Hub, npm, Ubuntu and PyPI. No data of yours is
  involved.
- Yahoo, TradingView and SIX are used through unofficial, undocumented endpoints. They can change or
  refuse requests at any time, and are meant here for personal use. All three answered correctly on
  22 December 2026.

## NVIDIA GPU

Ollama uses your GPU on its own. The default build runs the app's small models (risk, volatility,
simulation) on the CPU, which leaves all GPU memory to the language model.

To run them on the GPU too (adds several GB to the image):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Linux needs the NVIDIA Container Toolkit; Docker Desktop on Windows needs the WSL 2 backend and a
current NVIDIA driver. This GPU build has not been tested yet.

## Backup

Your data lives in the Docker volume `finanz-cockpit_cockpit-data`. `docker compose down` keeps it;
`docker compose down -v` **deletes it**.

```bash
docker compose stop
docker run --rm -v finanz-cockpit_cockpit-data:/data -v "${PWD}:/backup" ubuntu:24.04 tar czf /backup/cockpit-backup.tgz -C /data .
docker compose start
```

The backup holds everything, so store it somewhere encrypted. **Never commit personal data**: this
repository is public. `.gitignore` excludes `.env`, databases, uploads and backups.

## Keep the tax figures current

Update `backend/app/tax/params.py` every January.

- Federal values for 2026 and 2027 follow the tax law and the ESTV circular. Canton values were
  checked against the Zurich Wegleitung 2026; Zurich adjusts its tariff every two years.
- Thalwil's and the churches' tax multipliers can change every year.

## Development

```bash
cd backend
pip install -r requirements.txt pytest
python -m pytest
```

```bash
cd frontend
npm ci
npm run build
```
