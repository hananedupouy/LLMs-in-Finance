"""
server.py - THE WEB DEMO OF CHAPTER 8. Opens the pipeline in a browser.

    python server.py            then the page opens at http://127.0.0.1:8518

Type a ticker (TSLA, NVDA, MSFT...) and watch both LangGraph stages work:
the four analysts, the portfolio manager, the risk officer, then the bull, the
bear, the devil's advocate and the judge. For each node: the numbers its
fetcher returns (plain Python), the message its model receives, what the model
writes (word by word), and its instructions alongside.

The chapter's code is run UNCHANGED (see live_pipeline.py). This server uses
only Python's standard library, plus the chapter's own requirements.

LIVE runs need ANTHROPIC_API_KEY, OPENAI_API_KEY and internet, like
adversarial_debate.py. Every complete live run is saved in runs/ and can be
REPLAYED later with no key, no internet and no package installed, at the pace
it really happened.

EDUCATIONAL, PAPER ONLY: no broker, no order is ever placed.
"""

import json
import os
import re
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import warnings
warnings.filterwarnings("ignore", category=FutureWarning)  # yfinance noise

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "runs")
PORT = 8518   # if it is taken, the next free one is used

# One live run at a time: the chapter's graphs are shared, and so is the screen.
LIVE_RUN = threading.Lock()

# A replay never waits longer than this between two events (seconds), so a
# slow model in the recording does not become dead air.
MAX_REPLAY_GAP = 2.0

# What counts as a ticker: letters, digits and the symbols Yahoo uses (BRK-B, MC.PA, ^GSPC).
TICKER = re.compile(r"^[A-Z0-9.\-^=]{1,15}$")


def list_runs() -> list:
    """The recorded runs, newest first, with what they decided."""
    runs = []
    for name in sorted(os.listdir(RUNS), reverse=True) if os.path.isdir(RUNS) else []:
        if name.endswith(".json"):
            try:
                with open(os.path.join(RUNS, name), encoding="utf-8") as f:
                    meta = json.load(f)["meta"]
                runs.append({"file": name, **meta})
            except (OSError, ValueError, KeyError):
                continue
    return runs


def team() -> list:
    """The nodes and their instructions. From the chapter's code if it can be
    imported (packages installed, OPENAI_API_KEY set), otherwise from the
    newest recording, so replays work on any machine."""
    try:
        import live_pipeline
        return live_pipeline.team_sheet()
    except Exception:   # packages missing, or ChatOpenAI refusing to start without a key
        for run in list_runs():
            with open(os.path.join(RUNS, run["file"]), encoding="utf-8") as f:
                first = json.load(f)["events"][0]
            if first["type"] == "team":
                return first["seats"]
        return []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):   # keep the console quiet during the demo
        pass

    # --- small helpers ---------------------------------------------------
    def _send(self, body: bytes, kind: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data) -> None:
        self._send(json.dumps(data).encode(), "application/json")

    def _open_stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _event(self, data: dict) -> None:
        """Send one event to the page (Server-Sent Events format)."""
        self.wfile.write(f"data: {json.dumps(data, default=str)}\n\n".encode())
        self.wfile.flush()

    # --- routes -----------------------------------------------------------
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    self._send(f.read(), "text/html; charset=utf-8")
            elif url.path == "/api/team":
                self._json(team())
            elif url.path == "/api/runs":
                self._json(list_runs())
            elif url.path == "/report":
                path = os.path.join(HERE, "report.md")
                body = open(path, "rb").read() if os.path.exists(path) else b"No report yet."
                self._send(body, "text/plain; charset=utf-8")
            elif url.path == "/live":
                self._live(q)
            elif url.path == "/replay":
                self._replay(q)
            else:
                self._send(b"Not found", "text/plain", 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass   # the page was closed or reloaded mid-run: nothing to do

    def _live(self, q: dict) -> None:
        self._open_stream()
        ticker = q.get("ticker", "").strip().upper()
        if not TICKER.match(ticker):
            self._event({"type": "error", "message": f"Not a ticker: {ticker!r}. Try TSLA, NVDA or MSFT."})
            self._event({"type": "end"})
            return
        if not LIVE_RUN.acquire(blocking=False):
            self._event({"type": "error", "message": "A run is already in progress."})
            self._event({"type": "end"})
            return
        recording, start = [], time.time()
        # Parallel nodes run in separate threads: one writer at a time.
        write = threading.Lock()

        def emit(kind, **fields):
            event = {"type": kind, **fields}
            with write:
                recording.append({"t": round(time.time() - start, 3), **event})
                self._event(event)

        print(f"[live] {ticker}")
        try:
            import live_pipeline
            emit("team", seats=live_pipeline.team_sheet())   # replays carry their own team sheet
            live_pipeline.run(emit, ticker)
        except Exception as e:   # no key, no internet, a model error, the page closed...
            if e.__class__.__name__ == "PageGone" or isinstance(e, OSError):
                print("[live] the page disconnected, run stopped")
                return
            print(f"[live] error: {e.__class__.__name__}: {e}")
            self._event({"type": "error", "message": f"{e.__class__.__name__}: {e}"})
        finally:
            LIVE_RUN.release()
        self._save(recording)
        self._event({"type": "end"})

    def _save(self, recording: list) -> None:
        """Keep every COMPLETE live run, so it can be replayed offline."""
        final = next((e for e in recording if e["type"] == "final"), None)
        if not final:
            return
        os.makedirs(RUNS, exist_ok=True)
        stamp = datetime.now()
        name = f"{stamp:%Y%m%d-%H%M%S}-{re.sub(r'[^A-Za-z0-9]+', '_', final['ticker'])}.json"
        meta = {"ticker": final["ticker"], "committee": final["committee"],
                "judge": final["judge"], "recorded": f"{stamp:%Y-%m-%d %H:%M}"}
        with open(os.path.join(RUNS, name), "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "events": recording}, f, default=str)
        print(f"[live] saved for replay: runs/{name}")

    def _replay(self, q: dict) -> None:
        self._open_stream()
        name = os.path.basename(q.get("file", ""))   # never read outside runs/
        speed = float(q.get("speed", "1") or 1)
        try:
            with open(os.path.join(RUNS, name), encoding="utf-8") as f:
                events = json.load(f)["events"]
        except (OSError, ValueError, KeyError):
            self._event({"type": "error", "message": f"Recorded run not found: {name}"})
            self._event({"type": "end"})
            return
        print(f"[replay] {name}")
        # Pace against a clock rather than sleeping between events: Windows
        # cannot sleep less than ~15 ms, and a run has over a thousand events.
        start, clock, last = time.time(), 0.0, 0.0
        for e in events:
            clock += min(max(e["t"] - last, 0) / speed, MAX_REPLAY_GAP)
            last = e["t"]
            wait = start + clock - time.time()
            if wait > 0.005:
                time.sleep(wait)
            self._event({k: v for k, v in e.items() if k != "t"})
        self._event({"type": "end"})


def main() -> None:
    sys.path.insert(0, HERE)
    # On Windows, Python would otherwise let two programs share one port and
    # the browser could land on the OTHER one. Refuse sharing; try the next port.
    ThreadingHTTPServer.allow_reuse_address = False
    for port in range(PORT, PORT + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit(f"No free port between {PORT} and {PORT + 19}.")
    url = f"http://127.0.0.1:{port}"
    print("=" * 60)
    print("  CHAPTER 8 PIPELINE - web demo (educational, paper only)")
    print(f"  Open {url}   (Ctrl+C to stop)")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
