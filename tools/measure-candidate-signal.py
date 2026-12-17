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

The first event-anchored attempt chained: union-find over overlapping windows with no
bucket-common exclusion turned a whole busy tracker into one 775-row group, and the motivating
clusters sat inside it, guard-rejected as a unit. This reshape answers that with STAR GROUPING
around a rare anchor — each candidate group is the set of rows sharing one anchor marker
directly, and a marker anchors only if its document frequency is low enough that it cannot be a
topic word every row carries. Transitive chaining is gone by construction; a group is what its
anchor says it is.

Precision is the fold guard's job, and it is two-sided now: a fold passes on span (its rows are
close in time) OR on consistency (every member shares a marker rare enough to be the event, not
the topic). The span half alone killed a genuine retelling — three headlines of one visit, 34h
apart — that the model confirmed; the consistency half lets it through while a topic pair sharing
only a common word still fails.

This tool measures; it changes nothing. The shipping candidate rule (`_paraphrase_candidate_groups`)
and the knob are untouched — the event-anchored signal below is a measurement variant that lives
here, not in the pipeline.

    python tools/measure-candidate-signal.py <events.json> [options]

  --anchor-max-rows N  a marker anchors only if it appears in at most N rows (default 25). This is
                       the anti-chaining bar: a topic word carried by more rows than this never
                       anchors, so a busy tracker cannot chain into one group.
  --fold-max-span H    a fold passes on span <= H, or on consistency (default 24)
  --phrases-only       anchor only on multi-word named entities, not single proper nouns
  --list-limit N       how many groups to print in detail (default 60)
  --confirm            also ask the model per group (needs the run's .env), as measure-paraphrase-fold does

`events.json` is a list of event rows — the shape `events/<id>.json` holds (`text`, `date`, `source`,
`tier`, `type`, `snippet`). Read-only: no file is written, no knob is set, no event is folded.

Read the output as two numbers, never one. Recall: the rows the event-anchored signal puts in
bounded groups, and whether the targets you are measuring appear as their own groups rather than
inside a chain. Precision: how many the guard rejects and (with --confirm) how many the model would
fold, read by a human. Both must move the right way before llm_paraphrase_fold wakes.
"""
import argparse
import importlib.util
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except (AttributeError, ValueError):
    pass

ANCHOR_MAX_ROWS = 25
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


def _event_marker_sets(events, P, phrases_only=False):
    return [_event_markers(f"{P._ev_plain_text(ev)} {ev.get('snippet') or ''}", P, phrases_only)
            for ev in events]


def _marker_df(marker_sets):
    df = Counter()
    for ms in marker_sets:
        df.update(ms)
    return df


def _event_anchored_candidate_groups(marker_sets, df, anchor_max_rows=ANCHOR_MAX_ROWS):
    """Star grouping around rare anchors — ask A9's anti-chaining reshape. Each candidate group is
    the rows sharing one anchor marker directly; a marker anchors only if its document frequency is
    at most anchor_max_rows, so a topic word every row carries never chains them. Transitive
    union-find is gone: a group is exactly what its anchor says it is. A row belongs to the star of
    its rarest anchor (tie: the largest star), so the groups partition the rows and no row is folded
    twice — the rarest shared name is the best available signal of one discrete event, and preferring
    it keeps a genuine retelling from being swallowed by a bigger topic star it happens to sit in."""
    n = len(marker_sets)
    if n < 2:
        return []
    stars = defaultdict(list)
    for i in range(n):
        for m in marker_sets[i]:
            if df[m] <= anchor_max_rows:
                stars[m].append(i)
    stars = {a: rows for a, rows in stars.items() if len(rows) >= 2}
    if not stars:
        return []
    row_stars = defaultdict(list)
    for a, rows in stars.items():
        for i in rows:
            row_stars[i].append(a)
    home = {i: min(cands, key=lambda a: (df[a], -len(stars[a]))) for i, cands in row_stars.items()}
    groups = defaultdict(list)
    for i, a in home.items():
        groups[a].append(i)
    return [(a, sorted(rows)) for a, rows in groups.items() if len(rows) >= 2]


def _group_span_hours(gev):
    dates = [d for d in (_parse_dt(ev) for ev in gev) if d]
    if len(dates) < 2:
        return 0.0
    return (max(dates) - min(dates)).total_seconds() / 3600


def _fold_guard_ok(member_marker_sets, df, anchor_max_rows, span_hours,
                   max_span_hours=FOLD_MAX_SPAN_HOURS):
    """The precision half, two-sided. A fold passes on span — its rows are close in time — or on
    consistency — every member shares a marker rare enough to be the event, not the topic. The span
    half alone rejected a genuine retelling (three headlines of one visit, 34h apart); the
    consistency half lets it through, while a topic pair sharing only a common word still fails."""
    if span_hours <= max_span_hours:
        return True, "span"
    common = None
    for ms in member_marker_sets:
        common = set(ms) if common is None else (common & ms)
    if common:
        rare = sorted(m for m in common if df[m] <= anchor_max_rows)
        if rare:
            return True, "consistency"
    return False, "span and no rare marker shared by every member"


def _fmt_span(hours):
    return f"{hours:.0f}h" if hours < 48 else f"{hours / 24:.1f}d"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="measure-candidate-signal.py", add_help=True,
                                 description="Compare the shipping candidate signal with the "
                                             "event-anchored reshape and report both numbers.")
    ap.add_argument("events_json", help="path to an events.json (a list of event rows)")
    ap.add_argument("--anchor-max-rows", type=int, default=ANCHOR_MAX_ROWS,
                    help=f"a marker anchors only if it appears in at most this many rows "
                         f"(default {ANCHOR_MAX_ROWS}) — the anti-chaining bar")
    ap.add_argument("--fold-max-span", type=float, default=FOLD_MAX_SPAN_HOURS,
                    help=f"a fold passes on span <= this many hours, or on consistency "
                         f"(default {FOLD_MAX_SPAN_HOURS})")
    ap.add_argument("--phrases-only", action="store_true",
                    help="anchor only on multi-word named entities")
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
    marker_sets = _event_marker_sets(events, P, args.phrases_only)
    df = _marker_df(marker_sets)
    anch = _event_anchored_candidate_groups(marker_sets, df, args.anchor_max_rows)

    anch_rows = set()
    for _, g in anch:
        anch_rows.update(g)
    cur_rows = set()
    for g in cur:
        cur_rows.update(g)
    max_size = max((len(g) for _, g in anch), default=0)

    print(f"{len(events)} event(s) measured\n")
    print(f"  shipping signal  (>=2 shared rare entities, {P.LLM_PARAPHRASE_WINDOW_HOURS}h window, "
          f"bucket-common excluded): {len(cur)} group(s) covering {len(cur_rows)} row(s)")
    mode = "phrases only" if args.phrases_only else "phrases + single proper nouns"
    print(f"  event-anchored   (star around an anchor in <= {args.anchor_max_rows} rows, {mode}): "
          f"{len(anch)} group(s) covering {len(anch_rows)} row(s), largest {max_size} row(s)")
    print()

    guard_rejected = 0
    consistency_passed = 0
    proposed = 0
    rows_removed = 0
    reactions = 0
    shown = 0
    for anchor, g in sorted(anch, key=lambda ag: (min(ag[1]), ag[0])):
        gev = [events[i] for i in g]
        member_markers = [marker_sets[i] for i in g]
        span = _group_span_hours(gev)
        ok, reason = _fold_guard_ok(member_markers, df, args.anchor_max_rows, span, args.fold_max_span)
        types = {ev.get("type") for ev in gev}
        is_reaction = bool(types & {"opinion", "analysis"})
        if not ok:
            guard_rejected += 1
        elif reason == "consistency":
            consistency_passed += 1
        if is_reaction:
            reactions += 1
        if shown >= args.list_limit:
            continue
        shown += 1
        verdict = "ok" if ok else f"REJECT ({reason})"
        print(f"  anchor {anchor!r} · {len(g)} rows · span {_fmt_span(span)} · fold-guard {verdict}"
              f"{', reaction' if is_reaction else ''}:")
        for ev in gev:
            date = str(ev.get("date") or "?")[:10]
            print(f"        - {date}  {P._ev_plain_text(ev)[:88]}")
        if args.confirm and not is_reaction and ok:
            same = P._llm_confirm_paraphrase(gev)
            if same:
                proposed += 1
                rows_removed += len(g) - 1
                print(f"        -> model confirms FOLD ({len(g)} rows -> 1)")
            else:
                print("        -> model says keep (different events)")
        print()
    if len(anch) > args.list_limit:
        print(f"  … {len(anch) - args.list_limit} more group(s) not printed — raise --list-limit\n")

    print("summary")
    print(f"  recall     : the event-anchored signal puts {len(anch_rows)} row(s) in {len(anch)} "
          f"bounded group(s), largest {max_size} row(s); the shipping rule groups {len(cur_rows)} "
          f"row(s) in {len(cur)} group(s). Read the groups: the targets you measure should appear "
          f"as their own bounded group, not inside a chain.")
    print(f"  precision  : the guard rejects {guard_rejected} of {len(anch)} group(s)"
          + (f"; {consistency_passed} passed on consistency rather than span" if consistency_passed else "")
          + (f"; {reactions} reaction group(s) stay put" if reactions else ""))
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