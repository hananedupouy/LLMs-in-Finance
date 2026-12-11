# Chapter 8 web demo: the investment committee and the debate, live in a browser

This folder holds the code of Chapter 8 and a web page that shows it at work.
Type a ticker and watch the two stages, node by node:

- **Stage 1, the committee:** four analysts, the portfolio manager, the risk
  officer (`investment_committee.py`).
- **The veto check:** plain Python. After a risk veto the run stops here.
- **Stage 2, the debate:** bull, bear, devil's advocate, judge
  (`adversarial_debate.py`).

For each node the page shows the data that plain Python fetched, the message
sent to the model, the answer as it is written, and the node's instructions.

Educational, paper only. No order is ever placed. Not financial advice.

## What is in this folder

Everything the demo needs is here.

```
investment_committee.py     stage 1: the committee
adversarial_debate.py       stage 2: the debate, and the whole pipeline
requirements.txt            the packages the two files need
web-demo/
    server.py               the small web server
    live_pipeline.py        runs the two files above and reports to the page
    index.html              the page
    runs/                   recorded runs, for replay
```

The web demo runs the two chapter files **unchanged**: `live_pipeline.py`
imports them and only watches. The prompts, the models and the risk rules on
the page are read from their source, so nothing is copied.

## Requirements

- **Python 3.10 or newer.** Tested with 3.10 (live runs) and 3.15 (replays).
- **The packages**, for a live run:

  ```
  pip install -r requirements.txt
  ```

  They are `langgraph`, `langchain-anthropic`, `langchain-openai`,
  `langchain-core`, `yfinance` and `python-dotenv`. The web server itself uses
  only Python's standard library.
- **Internet**, for a live run: Yahoo Finance for the data, and the two model
  providers.

A replay of a recorded run needs none of this: any Python 3, no package, no
key, no internet.

## API keys

A live run needs **both** keys:

| Key | Used by |
|---|---|
| `ANTHROPIC_API_KEY` | nine seats: Claude Opus 4.7 (portfolio manager, risk officer, bull), Claude Sonnet 4.6 (fundamentals, technicals, macro, devil's advocate, judge), Claude Haiku 4.5 (sentiment) |
| `OPENAI_API_KEY` | one seat: the bear, on GPT-4o |

Set them in one of two ways:

1. **In the terminal**, before you start the server.

   PowerShell:

   ```powershell
   $env:ANTHROPIC_API_KEY = "sk-ant-..."
   $env:OPENAI_API_KEY = "sk-..."
   ```

   macOS or Linux:

   ```bash
   export ANTHROPIC_API_KEY="sk-ant-..."
   export OPENAI_API_KEY="sk-..."
   ```

2. **In a `.env` file in this folder**, next to `investment_committee.py`
   (not in `web-demo/`). The code reads it with `load_dotenv()`.

   ```
   ANTHROPIC_API_KEY=sk-ant-...
   OPENAI_API_KEY=sk-...
   ```

Never commit a `.env` file. The `.gitignore` of this folder already excludes it.

A live run is billed on both keys: 10 short model calls for a full run, 5 or 6
when the risk officer stops it.

## Launch

From this folder:

```
pip install -r requirements.txt
python web-demo/server.py
```

The page opens at <http://127.0.0.1:8518>. If that port is taken, the next free
one is used: the console prints the address. Stop the server with Ctrl+C.

`python web-demo/server.py --no-browser` starts the server without opening the
page.

## On the page

| What you do | What happens | Needs |
|---|---|---|
| Type a ticker, then **Run the pipeline** | Stage 1, the veto check, then stage 2. About 20 seconds for a full run, about 10 after a veto | both keys, the packages, internet |
| Pick a run, then **Replay** | A real past run is played back at the pace it happened | nothing |

Three recorded runs ship in `web-demo/runs/`. They were made with this code on
11 December 2026:

| Run | What it shows |
|---|---|
| TSLA | Risk veto on volatility: the run stops after stage 1, with no debate |
| NVDA | The same veto, on another ticker |
| MSFT | Approved by the risk officer: the debate runs, and the judge says HOLD |

Every complete live run is saved in `web-demo/runs/`, so it can be replayed
later. Record the tickers you plan to show, and replay them if the network
fails.

## Without the page

The two chapter files also run alone in a terminal. Both need the packages and
the keys:

```
python investment_committee.py     # stage 1 only, on TSLA
python adversarial_debate.py       # the whole pipeline, on NVDA
```

## Files

| File | Role |
|---|---|
| `investment_committee.py` | Stage 1: the data fetchers, four analysts, the portfolio manager, the risk officer |
| `adversarial_debate.py` | Stage 2, and `run_pipeline()`: committee, veto check, debate |
| `requirements.txt` | The packages the two files need |
| `web-demo/server.py` | The small web server: serves the page, streams a live run, saves and replays recordings |
| `web-demo/live_pipeline.py` | Runs the two graphs unchanged, with the veto check between them, and reports each step to the page |
| `web-demo/index.html` | The page. Self-contained: no internet font or library, so replays work offline |
| `web-demo/runs/` | Recorded live runs, for replay |
| `web-demo/report.md` | Generated by a live run: the full text of every node of the last run. Not committed |

## If something goes wrong

| What you see | Why | What to do |
|---|---|---|
| `ModuleNotFoundError` when you press **Run the pipeline** | The packages are not installed in the Python that runs `server.py` | Run `pip install -r requirements.txt` with that same Python |
| An error that names an API key | A key is missing or wrong | Set both keys, then restart the server. Replays still work |
| A change in the code does not show | The server loaded the code when it started | Restart the server |
