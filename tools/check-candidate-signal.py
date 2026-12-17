#!/usr/bin/env python3
"""Ask A9's reshape is measured the way its safety depends on: the event-anchored candidate signal
and the fold guard behave the way the two-sided call requires.

The shipping candidate rule (`_paraphrase_candidate_groups`) and the knob are untouched. This check
tests the MEASUREMENT variant that lives in tools/measure-candidate-signal.py, plus the property
that matters most: the reshape is additive, so the shipping rule still behaves exactly as before.

  * a multi-word named entity stays one marker ("West Bank" is not split into west + bank);
  * star grouping: two rows sharing a rare anchor are one candidate group, and a topic word carried
    by more rows than the anchor bar never chains a busy tracker into one group — the anti-chaining
    the first attempt lacked;
  * the named end-to-end fixtures the site measured — a summit speech (G20 shape), a visit retelling
    (Steinmeier shape), a multi-outlet statement (Bessent shape) — are caught as their own bounded
    groups, and the Bessent limit is honest: with the actor named differently and no shared rare
    marker, they are not linked;
  * the fold guard is two-sided: it passes on span, or on consistency (a rare marker shared by every
    member) when the span is too long, and it still rejects a topic pair sharing only a common word;
  * the harness is read-only: the knob is unchanged and the shipping rule still demands two rare.

Offline: the model is stubbed, nothing is asked of an endpoint, no file is written.

Run: python tools/check-candidate-signal.py
"""
import importlib.util
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                       # noqa: BLE001
    pass

fails = []


def ok(name, cond, detail=""):
    print(f"  [{'ok  ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def load_engine():
    spec = importlib.util.spec_from_file_location("pt_engine_candsig_check", os.path.join(ROOT, "ai-analyze-prod.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pt_engine_candsig_check"] = mod
    spec.loader.exec_module(mod)
    sys.path.insert(0, HERE)
    import ptconfig
    ptconfig.point_at_config(mod, quiet=True)
    return mod


def load_harness():
    spec = importlib.util.spec_from_file_location("pt_candsig_harness", os.path.join(HERE, "measure-candidate-signal.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pt_candsig_harness"] = mod
    spec.loader.exec_module(mod)
    return mod


def ev(text, date, type_="reporting", tier="context", src="Outlet"):
    return {"text": {"en": text}, "date": date, "type": type_, "tier": tier, "source": src,
            "snippet": "", "link": "https://example.test/x", "signal_level": "minor",
            "attestations": [], "effective_signal": 5}


def groups_for(M, P, events, phrases_only=False, anchor_max_rows=None):
    """Run the event-anchored signal over a fixture; return (groups, marker_sets, df). Groups are
    (anchor, [row indices]) — the star grouping's output."""
    if anchor_max_rows is None:
        anchor_max_rows = M.ANCHOR_MAX_ROWS
    ms = M._event_marker_sets(events, P, phrases_only)
    df = M._marker_df(ms)
    return M._event_anchored_candidate_groups(ms, df, anchor_max_rows), ms, df


def has_group(groups, idx_set):
    return any(idx_set <= set(g) for _, g in groups)


def main():
    P = load_engine()
    M = load_harness()

    def boom(*a, **k):
        raise AssertionError("the candidate-signal measurement asked the model")
    P._llm_chat = boom

    print("a multi-word named entity stays one marker")
    markers = M._event_markers("West Bank eviction reported", P)
    ok("West Bank is kept intact as one marker, not only west + bank",
       "west bank" in markers, f"markers={sorted(markers)}")
    ok("the single tokens are still present alongside the phrase",
       {"west", "bank"} <= markers, f"markers={sorted(markers)}")

    print("\nstar grouping: a shared rare anchor is one candidate group")
    rare = [ev("Harbor Accord signed in Geneva", "2026-12-10T09:00:00+00:00"),
            ev("Harbor Accord ratified in Geneva", "2026-12-10T15:00:00+00:00")]
    groups, _, _ = groups_for(M, P, rare)
    ok("two rows sharing a rare anchor form one candidate group",
       has_group(groups, {0, 1}), f"groups={groups}")

    print("\nanti-chaining: a topic word every row carries does not chain the busy tracker")
    # Six rows all carry "Metro" — with the anchor bar at 3 rows that word is too common to anchor,
    # so the tracker cannot chain into one group. A rare event inside it still forms its own group.
    busy = [ev(f"Metro council discussion {i}", "2026-12-10T09:00:00+00:00") for i in range(6)]
    busy += [ev("Harbor Accord signed in Geneva", "2026-12-10T12:00:00+00:00"),
             ev("Harbor Accord ratified in Geneva", "2026-12-10T13:00:00+00:00")]
    groups, _, _ = groups_for(M, P, busy, anchor_max_rows=3)
    ok("no group is larger than the rare event inside it — the topic word anchored nothing",
       not any(len(g) >= 4 for _, g in groups), f"groups={groups}")
    ok("the rare event inside the busy tracker still forms its own bounded group",
       has_group(groups, {6, 7}), f"groups={groups}")

    print("\nthe named end-to-end fixtures the site measured")
    # G20 shape — a summit speech carried across days. The shipping rule misses it (G20 is not a
    # token it keeps); the event-anchored signal catches the whole name as one bounded group.
    g20 = [ev("G20 Summit opens with remarks on trade", "2026-12-14T09:00:00+00:00"),
           ev("Leaders address the G20 Summit on trade", "2026-12-15T09:00:00+00:00"),
           ev("G20 Summit concludes with a trade statement", "2026-12-16T09:00:00+00:00")]
    ok("the shipping rule misses the summit speech",
       not any({0, 1, 2} <= set(g) for g in P._paraphrase_candidate_groups(g20)),
       f"shipping={P._paraphrase_candidate_groups(g20)}")
    g20_groups, _, _ = groups_for(M, P, g20)
    ok("the event-anchored signal catches it as one bounded group (the G20 shape)",
       has_group(g20_groups, {0, 1, 2}), f"groups={g20_groups}")
    # Steinmeier shape — a visit retelling, 34h apart. Caught as one group; the guard lets it through
    # on consistency, because the span half alone would reject it.
    stein = [ev("Steinmeier begins his visit", "2026-12-10T09:00:00+00:00"),
             ev("Steinmeier holds meetings during the visit", "2026-12-11T09:00:00+00:00"),
             ev("Steinmeier concludes his visit", "2026-12-11T19:00:00+00:00")]
    stein_groups, stein_ms, stein_df = groups_for(M, P, stein)
    ok("a visit retelling is caught as one group (the Steinmeier shape)",
       has_group(stein_groups, {0, 1, 2}), f"groups={stein_groups}")
    stein_span = M._group_span_hours(stein)
    stein_ok, stein_why = M._fold_guard_ok(stein_ms, stein_df, M.ANCHOR_MAX_ROWS, stein_span)
    ok("the 34h visit retelling passes the guard on consistency, not span",
       stein_ok and stein_why == "consistency",
       f"span={stein_span:.0f}h ok={stein_ok} why={stein_why}")
    # Bessent shape — a multi-outlet statement. Caught when the outlets share a rare event marker.
    bessent = [ev("Bessent unveils the Gaza reconstruction plan", "2026-12-08T09:00:00+00:00"),
               ev("US Treasury Secretary unveils the Gaza reconstruction plan", "2026-12-08T12:00:00+00:00")]
    bessent_groups, _, _ = groups_for(M, P, bessent)
    ok("a multi-outlet statement is caught when the outlets share a rare event marker (Bessent shape)",
       has_group(bessent_groups, {0, 1}), f"groups={bessent_groups}")
    # ...and the honest limit: with the actor named differently and no shared rare marker, they are
    # not linked. Entity overlap cannot resolve an actor an outlet refuses to name.
    bessent_alone = [ev("Bessent outlines the revenue plan", "2026-12-08T09:00:00+00:00"),
                     ev("US Treasury Secretary outlines the revenue plan", "2026-12-08T12:00:00+00:00")]
    alone_groups, _, _ = groups_for(M, P, bessent_alone)
    ok("with no shared rare marker the differently-named actor is not linked — an honest limit",
       not has_group(alone_groups, {0, 1}), f"groups={alone_groups}")

    print("\nthe fold guard is two-sided: span, or consistency when the span is too long")
    ok_span, why_span = M._fold_guard_ok([{"vance", "geneva"}, {"vance", "geneva"}],
                                         Counter({"vance": 2, "geneva": 2}), 25, 12.0)
    ok("a group spanning 12h passes on span", ok_span and why_span == "span", f"why={why_span}")
    ok_cons, why_cons = M._fold_guard_ok([{"steinmeier"}] * 3, Counter({"steinmeier": 3}), 25, 34.0)
    ok("a 34h group sharing a rare actor passes on consistency",
       ok_cons and why_cons == "consistency", f"why={why_cons}")
    ok_topic, why_topic = M._fold_guard_ok([{"metro"}, {"metro"}], Counter({"metro": 50}), 25, 48.0)
    ok("a 48h group sharing only a common topic word fails the guard",
       not ok_topic, f"why={why_topic}")

    print("\nthe harness is read-only: the knob and the shipping rule are untouched")
    ok("llm_paraphrase_fold is still 0 after the measurement ran", P.LLM_PARAPHRASE_FOLD == 0,
       f"LLM_PARAPHRASE_FOLD={P.LLM_PARAPHRASE_FOLD}")
    ship = P._paraphrase_candidate_groups([ev("Vance holds Geneva talks", "2026-12-10T09:00:00+00:00"),
                                           ev("Vance meets in Geneva", "2026-12-11T09:00:00+00:00"),
                                           ev("Senate votes on budget", "2026-12-10T10:00:00+00:00"),
                                           ev("Senate passes bill", "2026-12-11T10:00:00+00:00")])
    ok("the shipping candidate rule still demands two shared rare entities",
       len(ship) == 1 and set(ship[0]) == {0, 1}, f"shipping groups={ship}")

    print(("PASS: " if not fails else "FAIL: ") + f"{len(fails)} problem(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())