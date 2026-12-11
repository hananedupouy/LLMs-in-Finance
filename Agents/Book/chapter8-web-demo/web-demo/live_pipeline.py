"""
live_pipeline.py - CHAPTER 8's PIPELINE, told to a web page.

Nothing is decided here. The two LangGraph graphs come from the chapter's own
files, imported and run UNCHANGED:

    investment_committee.py   stage 1: 4 analysts -> portfolio manager -> risk officer
    adversarial_debate.py     stage 2: bull + bear -> devil's advocate -> judge

This file only WATCHES them and tells the page what happens, as it happens:

    seat_start   a node starts
    tool_call    the node calls one of the chapter's data fetchers (plain Python)...
    tool_result  ...and gets its numbers back, before any model is called
                 (the same two events show the portfolio manager's count of the
                 analysts' tilts: plain Python too, called before its model)
    llm_start    the exact message the node sends to its model
    delta        a few more words of the model's answer, as it streams
    risk_rule    the risk officer's hard rule fired, or did not
    seat_done    what the node wrote into the LangGraph state
    committee    stage 1's decision
    gate         the veto check between the stages: stop here, or go on to stage 2
    final        both decisions: the committee's and the judge's (or, after a
                 veto, the committee's alone: stage 2 was not run)

How it watches without changing the chapter's code:
  - each node function and each data fetcher is wrapped: the wrapper reports,
    calls the original, and returns its result untouched;
  - a LangChain callback reads each model call's input and streamed tokens;
  - the prompts and models shown on the page are READ FROM THE SOURCE CODE
    (the SystemMessage of each node), not copied here, so they cannot drift.

Where the chapter's code lives: the folder above this one.

KEEP IN SYNC: the only logic copied from the chapter is the hand-off between
the two stages, from run_pipeline() in adversarial_debate.py (see run() below).
That hand-off includes the veto check: the decision itself is not copied, it
is the chapter's own risk_blocked() that is called.

EDUCATIONAL, PAPER ONLY: no broker, no order is ever placed.
"""

import ast
import contextvars
import functools
import inspect
import math
import os
import sys
import textwrap
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.path.dirname(HERE)
sys.path.insert(0, CODE_DIR)

from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402

import investment_committee as ic  # noqa: E402  (stage 1, unchanged)
import adversarial_debate as ad  # noqa: E402    (stage 2, unchanged; needs OPENAI_API_KEY)

REPORT_FILE = os.path.join(HERE, "report.md")

# The chapter's data fetchers: plain Python, called by a node BEFORE its model.
FETCHERS = ("fetch_fundamentals", "compute_indicators", "fetch_news", "fetch_macro_snapshot")

# The chapter's count of the analysts' tilts: plain Python too, called by the
# portfolio manager BEFORE its model. If the chapter's code has no such
# function, the page shows no count.
COUNTER = "count_tilts"


# ---------------------------------------------------------------------------
# Reading the team sheet out of the chapter's source code
# ---------------------------------------------------------------------------
def _tree(obj):
    src = textwrap.dedent(inspect.getsource(obj))
    return src, ast.parse(src)


def _graph_nodes(module, builder) -> list:
    """(node id, function name) for every g.add_node("id", function) in a builder."""
    _, tree = _tree(builder)
    nodes = []
    for call in ast.walk(tree):
        if (isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "add_node"
                and isinstance(call.args[0], ast.Constant) and isinstance(call.args[1], ast.Name)):
            nodes.append((call.args[0].value, call.args[1].id))
    return nodes


STAGE1 = _graph_nodes(ic, ic.build_committee)   # fundamentals, technicals, ... risk_officer
STAGE2 = _graph_nodes(ad, ad.build_debate)      # bull, bear, devil, judge
MODULE_OF = {**{n: ic for n, _ in STAGE1}, **{n: ad for n, _ in STAGE2}}


def _prompt_text(expr, module) -> str:
    """The text of a prompt as written in the source: a plain string, or a
    string joined with constants of the module (such as PLAIN_STYLE)."""
    try:
        return ast.literal_eval(expr)
    except ValueError:   # not a bare literal: resolve the names in the module
        return eval(compile(ast.Expression(expr), "<prompt>", "eval"), vars(module))


def _model_info(model) -> dict:
    name = getattr(model, "model", None) or getattr(model, "model_name", None) or "?"
    family = {"ChatAnthropic": "Anthropic", "ChatOpenAI": "OpenAI"}.get(type(model).__name__, type(model).__name__)
    return {"model": name, "family": family}


def _seat_sheet(node_id: str, fn_name: str) -> dict:
    """What one node is told, which model it calls and which data it fetches,
    all read from the function's own source."""
    module = MODULE_OF[node_id]
    fn = getattr(module, fn_name)
    fn = getattr(fn, "__wrapped__", fn)          # read the original, not our wrapper
    src, tree = _tree(fn)
    system, model_var, fetchers, ifs, counts = None, None, [], [], False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = getattr(node.func, "id", None)
            if called == "SystemMessage" and system is None:
                for kw in node.keywords:
                    if kw.arg == "content":
                        system = _prompt_text(kw.value, module)
            if called in FETCHERS and called not in fetchers:
                fetchers.append(called)
            if called == COUNTER:
                counts = True
            if (getattr(node.func, "attr", None) == "invoke" and isinstance(node.func.value, ast.Name)
                    and model_var is None):
                model_var = node.func.value.id
        if isinstance(node, ast.If):
            # padded: keep the first line's indent, so the snippet dedents cleanly
            ifs.append(textwrap.dedent(ast.get_source_segment(src, node, padded=True)))
    model = getattr(module, model_var, None) if model_var else None
    sheet = {"id": node_id, "function": fn_name, "file": os.path.basename(module.__file__),
             **(_model_info(model) if model is not None else {"model": "no model", "family": ""}),
             "instructions": system or "",
             "data": [{"name": f, "description": (inspect.getdoc(getattr(ic, f)) or "").split("\n\n")[0]}
                      for f in fetchers]}
    if ifs:   # the risk officer: its plain-Python rules, exactly as written
        sheet["code"] = ifs
    if counts:   # the portfolio manager: the count it calls, exactly as written
        count = getattr(ic, COUNTER)
        sheet["count"] = textwrap.dedent(inspect.getsource(getattr(count, "__wrapped__", count))).strip()
    return sheet


def _gate_sheet():
    """The veto check between the two stages, exactly as written in the
    chapter's code: risk_blocked() and the `if` in run_pipeline() that uses it.
    None if the chapter's code has no such check: then the debate always runs."""
    gate = getattr(ad, "risk_blocked", None)
    if gate is None:
        return None
    src, tree = _tree(ad.run_pipeline)
    ifs = [textwrap.dedent(ast.get_source_segment(src, node, padded=True))
           for node in ast.walk(tree) if isinstance(node, ast.If)]
    return {"id": "gate", "function": "risk_blocked", "file": os.path.basename(ad.__file__),
            "model": "no model", "family": "", "instructions": "", "data": [],
            "code": [textwrap.dedent(inspect.getsource(gate)).strip(),
                     "# in run_pipeline(), right after the committee:\n" + "\n".join(ifs)]}


def team_sheet() -> list:
    """Every node of both graphs, in order: shown on the page before a run.
    The veto check comes last: it is not a node, it has no model."""
    gate = _gate_sheet()
    return [_seat_sheet(n, f) for n, f in STAGE1 + STAGE2] + ([gate] if gate else [])


# ---------------------------------------------------------------------------
# Watching the run
# ---------------------------------------------------------------------------
class PageGone(Exception):
    """The browser tab was closed: stop the run instead of paying for it."""


# Which node is running, in this thread. LangGraph runs parallel nodes in
# separate threads, each with its own copy of this variable.
SEAT = contextvars.ContextVar("seat", default=None)

_run = {"emit": None, "gone": False, "llm": set()}


def _clean(x):
    """JSON-safe copy: a float that is not a number becomes the text 'nan',
    which is what the model really received."""
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return str(x)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def _send(kind: str, **fields) -> None:
    if _run["emit"] is None or _run["gone"]:
        return
    try:
        _run["emit"](kind, **_clean(fields))
    except OSError:          # the page disconnected
        _run["gone"] = True


def _watch_node(node_id, fn):
    @functools.wraps(fn)
    def node(state):
        if _run["gone"]:
            raise PageGone()
        SEAT.set(node_id)
        _send("seat_start", seat=node_id)
        out = fn(state)                                   # the chapter's own node
        if node_id == "risk_officer" and node_id not in _run["llm"]:
            # It returned without calling its model: the hard rule fired.
            _send("risk_rule", seat=node_id, passed=False, detail=out.get("risk_verdict", ""))
        _send("seat_done", seat=node_id, output=out)
        if _run["gone"]:
            raise PageGone()
        return out
    node._watched = True
    return node


def _watch_fetcher(name, fn, title=None, shown_args=None):
    """title and shown_args are for the count: the page gives it its own heading,
    and prints the argument's name instead of the whole state."""
    @functools.wraps(fn)
    def fetch(*args, **kwargs):
        seat = SEAT.get()
        _send("tool_call", seat=seat, tool=name, title=title,
              args=shown_args or ", ".join(repr(a) for a in args))
        out = fn(*args, **kwargs)                         # the chapter's own fetcher
        _send("tool_result", seat=seat, tool=name, output=out)
        return out
    fetch._watched = True
    return fetch


def _install_watchers() -> None:
    """Wrap each node and fetcher once. The graphs look these names up when
    they are built, and the nodes look the fetchers up when they run, so the
    wrappers are used without editing a line of the chapter's files."""
    for nodes, module in ((STAGE1, ic), (STAGE2, ad)):
        for node_id, fn_name in nodes:
            fn = getattr(module, fn_name)
            if not getattr(fn, "_watched", False):
                setattr(module, fn_name, _watch_node(node_id, fn))
    for name in FETCHERS:
        fn = getattr(ic, name)
        if not getattr(fn, "_watched", False):
            setattr(ic, name, _watch_fetcher(name, fn))
    count = getattr(ic, COUNTER, None)
    if count is not None and not getattr(count, "_watched", False):
        setattr(ic, COUNTER, _watch_fetcher(COUNTER, count, shown_args="state",
                                            title="The count, in plain Python (no AI)"))


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):   # content blocks
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return ""


class _Tap(BaseCallbackHandler):
    """Reads every model call made inside a node: its input and its tokens."""

    def on_chat_model_start(self, serialized, messages, **kwargs):
        seat = SEAT.get() or (kwargs.get("metadata") or {}).get("langgraph_node")
        _run["llm"].add(seat)
        if seat == "risk_officer":
            _send("risk_rule", seat=seat, passed=True, detail="")
        human = "\n\n".join(_text(m.content) for m in messages[0] if m.type != "system")
        _send("llm_start", seat=seat, input=human)

    def on_llm_new_token(self, token, **kwargs):
        text = token if isinstance(token, str) else ""
        if not text and kwargs.get("chunk") is not None:
            text = _text(getattr(getattr(kwargs["chunk"], "message", None), "content", ""))
        if text:
            _send("delta", seat=SEAT.get(), text=text)


def _stream(graph, initial: dict) -> dict:
    """Run one compiled graph, exactly like .invoke(), and return its final state.
    stream_mode "messages" is what makes the models stream token by token."""
    final = initial
    for mode, payload in graph.stream(initial, {"callbacks": [_Tap()]},
                                      stream_mode=["messages", "values"]):
        if mode == "values":
            final = payload
    return final


def run(emit, ticker: str) -> None:
    """The full pipeline, committee then debate, as adversarial_debate.run_pipeline()."""
    _install_watchers()
    _run.update(emit=emit, gone=False, llm=set())
    try:
        # --- Stage 1: the committee (investment_committee.py) -----------------
        emit("stage", stage="committee")
        start = {k: "" for k in ic.CommitteeState.__annotations__}
        start["ticker"] = ticker
        committee = _stream(ic.build_committee(), start)
        emit("committee", ticker=ticker, decision=committee["final_decision"],
             risk_verdict=committee["risk_verdict"])

        # --- The veto check between the stages ---------------------------------
        # KEEP IN SYNC with run_pipeline(): if the risk officer stopped the trade,
        # the pipeline ends here and the debate is never called. The chapter's own
        # risk_blocked() decides. A copy of the chapter without it has no check.
        gate = getattr(ad, "risk_blocked", None)
        if gate is not None:
            blocked = gate(committee)
            emit("gate", blocked=blocked, decision=committee["final_decision"])
            if blocked:
                write_report(committee, None, REPORT_FILE)
                emit("final", ticker=ticker, committee=committee["final_decision"],
                     judge=None, judge_verdict="", risk_verdict=committee["risk_verdict"],
                     stopped=True)
                return

        # --- Stage 2: the debate (adversarial_debate.py) -----------------------
        # KEEP IN SYNC with run_pipeline(): what the debate receives.
        emit("stage", stage="debate")
        start = {k: "" for k in ad.DebateState.__annotations__}
        start.update(ticker=ticker, committee_thesis=committee["pm_thesis"],
                     committee_decision=committee["final_decision"])
        debate = _stream(ad.build_debate(), start)
        if _run["gone"]:
            raise PageGone()

        write_report(committee, debate, REPORT_FILE)
        emit("final", ticker=ticker, committee=committee["final_decision"],
             judge=debate["final_decision"], judge_verdict=debate["judge_verdict"],
             risk_verdict=committee["risk_verdict"])
    finally:
        _run.update(emit=None, llm=set())


# ---------------------------------------------------------------------------
# The audit trail (the chapter prints to the console; the page links to this)
# ---------------------------------------------------------------------------
def write_report(c: dict, d, path: str) -> None:
    """c is the committee's final state. d is the debate's, or None when the
    veto check stopped the pipeline after stage 1."""
    def section(title, body):
        return f"## {title}\n\n{body.strip() or '(empty)'}\n"

    parts = [
        f"# Chapter 8 pipeline - {c['ticker']}\n",
        f"Run from the web demo on {datetime.now():%Y-%m-%d %H:%M}. Code: `{CODE_DIR}`.\n",
        "> Educational exercise, paper only. Not financial advice. No order was placed.\n",
        f"- **Committee (stage 1) said:** {c['final_decision']}",
        (f"- **Debate judge (stage 2) says:** {d['final_decision']}\n" if d else
         "- **Stage 2 (the debate):** not run. The risk officer stopped the trade, "
         "so the veto check ended the pipeline after stage 1.\n"),
        "# Stage 1 - the investment committee\n",
        section("Portfolio manager - thesis", c["pm_thesis"]),
        section("Risk officer - verdict", c["risk_verdict"]),
        section("Fundamentals analyst", c["fundamentals_report"]),
        section("Technicals analyst", c["technicals_report"]),
        section("Sentiment analyst", c["sentiment_report"]),
        section("Macro analyst", c["macro_report"]),
    ]
    if d:
        parts += [
            "# Stage 2 - the adversarial debate\n",
            section("Bull case", d["bull_case"]),
            section("Bear case", d["bear_case"]),
            section("Devil's critique", d["devil_critique"]),
            section("Judge verdict", d["judge_verdict"]),
        ]
    else:
        parts.append("# Stage 2 - the adversarial debate\n\nNot run: no bull, bear, "
                     "devil's advocate or judge was called.\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
