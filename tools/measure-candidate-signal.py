#!/usr/bin/env python3
"""Ask A9's measurement harness — run the shipping candidate signal and the event-anchored reshape
over an archive export and report BOTH numbers before any bar moves.

W7's paraphrase fold ships off (`llm_paraphrase_fold = 0`). The archive measurement of 2026-12-17
found two things at once, pulling in opposite directions:

  * precision — the model's fold verdicts were 2 of 4 false, so the knob stays off; and
  * recall — the clusters that motivated the fold (one summit speech carried as many rows, one
    statement carried by many outlets) were not candidates at all. The shipping rule needs two
    shared *rare* single-token entities behind a >25% bucket-common exclusion, and the actors that
    link a retelling are exactly what the cutoff removes — while the entity extractor splits a
    multi-word name ("West Bank" -> west + bank) into tokens that chain topic rows.

Widening the candidates without touching the fold logic would put MORE groups in front of a
50%-precision verdict and fail the gate harder. So any reshape is two-sided: a recall half (this
tool's event-anchored candidate signal) and a precision half (the date-proximity fold guard). The
measurement must show recall up AND the false-merge rate held — a signal that adds groups the model
then folds wrongly is a regression, not a win.

This tool measures; it changes nothing. The shipping candidate rule (`_paraphrase_candidate_groups`)
and the knob are untouched — the event-anchored signal below is a measurement variant that lives
here, not in the pipeline.

    python tools/measure-candidate-signal.py <events.json> [options]

  --window H          candidate window in hours            (default 48; the shipping rule uses 72)
  --min-singles N     single proper nouns a pair must share (default 2; a shared phrase needs 1)
  --phrases-only      anchor only on multi-word named entities, not single proper nouns
  --fold-max-span H   reject a fold whose rows span more     (default 24)
  --list-limit N      how many groups to print in detail     (default 60)
  --confirm           also ask the model per group (needs the run's .env), as measure-paraphrase-fold does

`events.json` is a list of event rows — the shape `events/<id>.json` holds (`text`, `date`, `source`,
`tier`, `type`, `snippet`). Read-only: no file is written, no knob is set, no event is folded.

Read the output as two numbers, never one. Recall: how many groups the event-anchored signal adds
that the shipping rule missed. Precision: how many of those the fold guard rejects, and (with
--confirm) how many the model would fold. Both must move the right way before llm_paraphrase_fold
wakes, and every proposed fold gets read by a human first.
"""
import argparse
import importlib.util
import io
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except (AttributeError, ValueError):
    pass

EVENT_WINDOW_HOURS = 48
EVENT_MIN_SINGLES = 2
FOLD_MAX_SPAN_HOURS = 24
LIST_LIMIT = 60

# A proper-noun token. Mirrors the engine's extractor but also keeps alphanumeric event names the
# single-token rule drops ("G20", "COP28") and runs that let a multi-word name stay one unit.
_PT = (r"(?:[A-Z][A-Za-z'\u2019\-]*\d[\d,.%]*"   # G20, COP28 — capital-led with digits
       r"|[A-Z][A-Za-z'\u2019\-]+"               # West, Trump — a capitalized word
       r"|[A-Z]{2,}"                             # US, NATO — an acronym
       r"|\d[\d,.%]{2,})")                       # 2026, 150 — a number
# A maximal run of two or more consecutive proper-noun tokens: a multi-word named entity.
_PHRASE_RE = re.compile(rf"\b{_PT}(?:\s{_PT})+\b")


def _load_engine():
    spec = importlib.util.spec_from_file_location("pt_engine_candsig", os.path.join(ROOT, "ai-analyze-prod.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pt_engine_candsig"] = mod
    spec.loader.exec_module(mod)
    sys.path.insert(0, HERE)
    import ptconfig
    ptconfig.point_at_config(mod, quiet=True)
    return mod


def _parse_dt(ev):
    try:
        return datetime.fromisoformat(str(ev.get("date") or "").replace("Z", "+00:00"))
    except Exception:                                       # noqa: BLE001
        return None


def _event_markers(raw, P, phrases_only=False):
    """Named-event markers for one row. A multi-word proper-noun run is kept intact — "West Bank"
    stays one marker, the unit the shipping extractor splits into west + bank. Single proper nouns
    are added only when phrases_only is off."""
    raw = raw or ""
    markers = set()
    if not phrases_only:
        markers |= P._event_entities(raw)
    for phrase in _PHRASE_RE.findall(raw):
        markers.add(" ".join(phrase.lower().split()))
    return markers


def _event_anchored_candidate_groups(events, P, window_hours=EVENT_WINDOW_HOURS,
                                     min_singles=EVENT_MIN_SINGLES, phrases_only=False):
    """The event-anchored candidate signal — ask A9's recall half. Rows inside the window that share
    a named event: at least one whole multi-word marker, or enough single proper nouns. There is no
    bucket-common cutoff here on purpose — the tight window and the marker are the recall guard, and
    precision is the fold guard's job, measured separately below."""
    n = len(events)
    if n < 2:
        return []
    texts = [f"{P._ev_plain_text(ev)} {ev.get('snippet') or ''}" for ev in events]
    markers = [_event_markers(t, P, phrases_only) for t in texts]
    dates = [_parse_dt(ev) for ev in events]
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if dates[i] and dates[j]:
                if abs((dates[i] - dates[j]).total_seconds()) / 3600 > window_hours:
                    continue
            shared = markers[i] & markers[j]
            shared_phrases = sum(1 for m in shared if " " in m)
            shared_singles = len(shared) - shared_phrases
            if shared_phrases >= 1 or shared_singles >= min_singles:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
    buckets = {}
    for i in range(n):
        buckets.setdefault(find(i), []).append(i)
    return [g for g in buckets.values() if len(g) >= 2]


def _group_span_hours(gev):
    dates = [d for d in (_parse_dt(ev) for ev in gev) if d]
    if len(dates) < 2:
        return 0.0
    return (max(dates) - min(dates)).total_seconds() / 3600


def _fold_guard_ok(gev, max_span_hours=FOLD_MAX_SPAN_HOURS):
    """The precision half. A fold whose rows span more than the guard is rejected before the model is
    even asked — two demolition reports three days apart are the case it exists to catch, and a
    group that straddles the guard is more likely a topic than one development."""
    return _group_span_hours(gev) <= max_span_hours


def _fmt_span(hours):
    return f"{hours:.0f}h" if hours < 48 else f"{hours / 24:.1f}d"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="measure-candidate-signal.py", add_help=True,
                                 description="Compare the shipping candidate signal with the "
                                             "event-anchored reshape and report both numbers.")
    ap.add_argument("events_json", help="path to an events.json (a list of event rows)")
    ap.add_argument("--window", type=float, default=EVENT_WINDOW_HOURS,
                    help=f"candidate window in hours (default {EVENT_WINDOW_HOURS})")
    ap.add_argument("--min-singles", type=int, default=EVENT_MIN_SINGLES,
                    help=f"single proper nouns a pair must share (default {EVENT_MIN_SINGLES})")
    ap.add_argument("--phrases-only", action="store_true",
                    help="anchor only on multi-word named entities")
    ap.add_argument("--fold-max-span", type=float, default=FOLD_MAX_SPAN_HOURS,
                    help=f"reject a fold whose rows span more than this (default {FOLD_MAX_SPAN_HOURS})")
    ap.add_argument("--list-limit", type=int, default=LIST_LIMIT,
                    help=f"how many groups to print in detail (default {LIST_LIMIT})")
    ap.add_argument("--confirm", action="store_true",
                    help="also ask the model per group (needs the run's .env)")
    args = ap.parse_args(argv)

    try:
        events = json.load(io.open(args.events_json, encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"cannot read {args.events_json}: {e}")
        return 2
    if not isinstance(events, list):
        print("events.json must be a list of event rows")
        return 2

    P = _load_engine()
    cur = P._paraphrase_candidate_groups(events)
    anch = _event_anchored_candidate_groups(events, P, args.window, args.min_singles, args.phrases_only)

    cur_sets = {frozenset(g) for g in cur}
    anch_sets = {frozenset(g) for g in anch}
    overlap = cur_sets & anch_sets
    new = anch_sets - cur_sets
    lost = cur_sets - anch_sets

    print(f"{len(events)} event(s), {len(anch)} tracker(s) worth of rows measured together\n")
    print(f"  shipping signal  (>=2 shared rare entities, {P.LLM_PARAPHRASE_WINDOW_HOURS}h window, "
          f"bucket-common excluded): {len(cur)} group(s)")
    mode = "phrases only" if args.phrases_only else f">=1 phrase or >= {args.min_singles} singles"
    print(f"  event-anchored   ({mode}, {args.window:g}h window, no bucket-common cutoff): "
          f"{len(anch)} group(s)")
    print(f"  overlap {len(overlap)}  ·  NEW (recall gain) {len(new)}  ·  lost {len(lost)}\n")

    guard_rejected = 0
    proposed = 0
    rows_removed = 0
    reactions = 0
    shown = 0
    for g in sorted(anch, key=lambda g: (min(g), g)):
        gev = [events[i] for i in g]
        span = _group_span_hours(gev)
        guard_ok = _fold_guard_ok(gev, args.fold_max_span)
        types = {ev.get("type") for ev in gev}
        is_reaction = bool(types & {"opinion", "analysis"})
        in_cur = frozenset(g) in cur_sets
        if not guard_ok:
            guard_rejected += 1
        if is_reaction:
            reactions += 1
        if shown >= args.list_limit:
            continue
        shown += 1
        tag = "both" if in_cur else "NEW "
        verdict = "ok" if guard_ok else f"REJECT (span > {args.fold_max_span:g}h)"
        print(f"  [{tag}] {len(gev)} rows · span {_fmt_span(span)} · fold-guard {verdict}"
              f"{', reaction' if is_reaction else ''}:")
        for ev in gev:
            date = str(ev.get("date") or "?")[:10]
            print(f"        - {date}  {P._ev_plain_text(ev)[:88]}")
        if args.confirm and not is_reaction and guard_ok:
            same = P._llm_confirm_paraphrase(gev)
            if same:
                proposed += 1
                rows_removed += len(gev) - 1
                print(f"        -> model confirms FOLD ({len(gev)} rows -> 1)")
            else:
                print("        -> model says keep (different events)")
        print()
    if len(anch) > args.list_limit:
        print(f"  … {len(anch) - args.list_limit} more group(s) not printed — raise --list-limit\n")

    print("summary")
    print(f"  recall     : the event-anchored signal adds {len(new)} group(s) the shipping rule "
          f"missed (and drops {len(lost)})")
    print(f"  precision  : the {args.fold_max_span:g}h fold-max-span guard rejects {guard_rejected} "
          f"of {len(anch)} group(s)" + (f"; {reactions} reaction group(s) stay put" if reactions else ""))
    if args.confirm:
        print(f"  folds      : the model would fold {proposed} group(s), removing {rows_removed} "
              f"row(s) — read each before any bar moves")
    else:
        print("  folds      : not asked (add --confirm to put the model's verdicts on top of the guard)")
    print("\nJudge it as two numbers, never one. Recall up AND the false-merge rate held, or the "
          "signal is a\nregression. A false merge hides a row from the timeline, so a wider net that "
          "the model folds\nwrongly is worse than the status quo. Until then llm_paraphrase_fold "
          "stays at 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())