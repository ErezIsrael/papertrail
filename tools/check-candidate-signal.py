#!/usr/bin/env python3
"""Ask A9's reshape is measured the way its safety depends on: the event-anchored candidate signal
and the fold guard behave the way the two-sided call requires.

The shipping candidate rule (`_paraphrase_candidate_groups`) and the knob are untouched. This check
tests the MEASUREMENT variant that lives in tools/measure-candidate-signal.py, plus the property
that matters most: the reshape is additive, so the shipping rule still behaves exactly as before.

  * a multi-word named entity stays one marker ("West Bank" is not split into west + bank);
  * two rows sharing a named event inside the window are a candidate the shipping rule can miss —
    the bucket-common exclusion is what hides them — and outside the window are not;
  * two rows sharing a single proper noun are not a candidate (min_singles), and phrases_only
    anchors only on whole multi-word names;
  * the fold guard rejects a fold whose rows span more than the limit and allows one inside it;
  * the harness is read-only: the knob is unchanged and the shipping rule still demands two rare.

Offline: the model is stubbed, nothing is asked of an endpoint, no file is written.

Run: python tools/check-candidate-signal.py
"""
import importlib.util
import os
import sys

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

    print("\nthe event-anchored signal catches what the shipping rule's cutoff hides")
    # "Bank" is in all five rows, so the shipping rule's bucket-common exclusion makes it common;
    # the two West Bank rows are then left sharing only {west} — below min_shared=2 — and never
    # become a candidate. The whole phrase "west bank" is what anchors them.
    bank_rows = [ev("West Bank eviction reported", "2026-12-10T09:00:00+00:00"),
                 ev("West Bank protest reported", "2026-12-10T10:00:00+00:00"),
                 ev("Bank stocks rally", "2026-12-10T11:00:00+00:00"),
                 ev("Bank bonds mature", "2026-12-10T12:00:00+00:00"),
                 ev("Bank fees rise", "2026-12-10T13:00:00+00:00")]
    cur = P._paraphrase_candidate_groups(bank_rows)
    anch = M._event_anchored_candidate_groups(bank_rows, P)
    ok("the shipping rule does not group the two West Bank rows (one shared rare entity)",
       not any({0, 1} <= set(g) for g in cur), f"shipping groups={cur}")
    ok("the event-anchored signal groups them on the shared phrase",
       any({0, 1} <= set(g) for g in anch), f"event-anchored groups={anch}")

    print("\nan alphanumeric event name (G20) anchors a multi-word phrase the single rule drops")
    g20 = [ev("G20 Summit opens in Delhi", "2026-12-14T09:00:00+00:00"),
           ev("G20 Summit concludes", "2026-12-14T18:00:00+00:00")]
    ok("the shipping rule misses it (G20 is not even a token it keeps, only 'summit' is shared)",
       not any({0, 1} <= set(g) for g in P._paraphrase_candidate_groups(g20)),
       f"shipping groups={P._paraphrase_candidate_groups(g20)}")
    ok("the event-anchored signal catches the whole 'G20 Summit' name",
       any({0, 1} <= set(g) for g in M._event_anchored_candidate_groups(g20, P)),
       f"event-anchored groups={M._event_anchored_candidate_groups(g20, P)}")

    print("\nthe window still bounds the candidate")
    far = [ev("West Bank eviction reported", "2026-12-10T09:00:00+00:00"),
           ev("West Bank protest reported", "2026-12-20T09:00:00+00:00")]
    ok("the same named event ten days apart is not one candidate group",
       M._event_anchored_candidate_groups(far, P) == [],
       f"groups={M._event_anchored_candidate_groups(far, P)}")

    print("\na single shared proper noun is not enough; phrases_only anchors only on whole names")
    one = [ev("Senate votes on budget", "2026-12-10T09:00:00+00:00"),
           ev("Senate passes bill", "2026-12-11T09:00:00+00:00")]
    ok("two rows sharing one proper noun are not a candidate (min_singles=2)",
       M._event_anchored_candidate_groups(one, P) == [],
       f"groups={M._event_anchored_candidate_groups(one, P)}")
    two_singles = [ev("Vance holds Geneva talks", "2026-12-10T09:00:00+00:00"),
                   ev("Vance meets in Geneva", "2026-12-11T09:00:00+00:00")]
    ok("two rows sharing two proper nouns are a candidate",
       any({0, 1} <= set(g) for g in M._event_anchored_candidate_groups(two_singles, P)),
       f"groups={M._event_anchored_candidate_groups(two_singles, P)}")
    ok("phrases_only drops them: Vance and Geneva are not one consecutive name",
       M._event_anchored_candidate_groups(two_singles, P, phrases_only=True) == [],
       f"groups={M._event_anchored_candidate_groups(two_singles, P, phrases_only=True)}")
    ok("phrases_only keeps a whole multi-word name",
       any({0, 1} <= set(g) for g in M._event_anchored_candidate_groups(bank_rows[:2], P, phrases_only=True)),
       f"groups={M._event_anchored_candidate_groups(bank_rows[:2], P, phrases_only=True)}")

    print("\nthe fold guard: a fold whose rows span too long is rejected before the model is asked")
    wide = [ev("West Bank eviction reported", "2026-12-13T16:55:00+00:00"),
            ev("West Bank homes demolished", "2026-12-16T08:52:00+00:00")]
    ok("a group spanning ~64h is rejected by the 24h fold-max-span",
       not M._fold_guard_ok(wide, 24), f"span={M._group_span_hours(wide):.1f}h")
    ok("the span is measured in hours", abs(M._group_span_hours(wide) - 63.95) < 0.1,
       f"span={M._group_span_hours(wide):.2f}h")
    tight = [ev("Vance holds Geneva talks", "2026-12-10T09:00:00+00:00"),
             ev("Vance meets in Geneva", "2026-12-10T21:00:00+00:00")]
    ok("a group spanning 12h is allowed by the 24h fold-max-span",
       M._fold_guard_ok(tight, 24), f"span={M._group_span_hours(tight):.0f}h")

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