# papertrail — the engine

This directory is the **engine**: a general tool that reads feeds about a subject, asks a local model
what matters, and builds and publishes a site that says so. It is not a site. Nothing in this tree
describes one subject, one operator's sources, or one deployment's infrastructure.

Pi project root for engine work. Site deployments live in other projects:

| project | what it is | engine |
|---|---|---|
| `projects/peace-paths` | the live deployment: Peace Paths (Middle East peace initiatives, Hebrew/English/Arabic) | pinned copy, `ENGINE.lock` |
| `projects/inspection-watch` | a second site built from the engine (nuclear-inspection tracking, English) | pinned copy, `ENGINE.lock` |

## The one rule

**Engine code is edited here, in a site checkout never.** A site repository receives the engine as a
pinned copy at a tag, and updates by bumping that pin:

```bash
python -X utf8 "<site checkout>/tools/papertrail-vendor.py" \
    --dest "<site checkout>" --revendor \
    --engine "C:/Users/Erez/.pi/agent/projects/papertrail" --tag v0.9.9
```

`--revendor` asks whose change each file is: engine-only changes land, files the site edited are left
alone, and a site's own `.gitignore` is never touched. The tool that makes the pin is itself checked —
`tools/check-vendor.py` runs the whole lifecycle against real tags.

A site repo never fetches the engine at run time. The version it runs is the version it committed.

## Release flow

1. Change the engine here. Bump `SCRIPT_VERSION` in `ai-analyze-prod.py` with a suffix that says what
   the release fixes (`3.14.6-an-endpoint-claim-is-not-a-site-lock`).
2. `python -X utf8 tools/run-checks.py` here. A clone of this tree has no site config, so the battery
   must pass against the `.example` mocks and say loudly which checks skipped and why.
3. `git tag -a vX.Y.Z`, push `main` and the tag.
4. Re-vendor each site, run its battery, commit the pin bump in that site.
5. The deployment pushes to GitHub; Cloudflare and the update server follow that push.

## What belongs here, and what does not

- **Here:** the pipeline, `pt.py`, the Pages Functions, the default frontend template with
  `{{markers}}`, example mocks (`*.example.json`), the checks, `CONTRACT.md`, `docs/invariants.md`.
- **Never here:** a subject's feeds, categories, keywords, vocabulary bans, prompts with editorial
  policy, model names, KV namespace ids, LAN addresses, a site's brand or fonts, runtime state
  (`app/data.json`, `.state/`, `corpus/`, `staging/`, `.locks/`).
- A site's identity is `site.json` **in the site repo**; the payload carries `meta` so the Functions and
  the frontend can read who the site is and where it lives.

## Read before changing behaviour

- `CONTRACT.md` — what a site feeds the engine and what the engine publishes. Protocol fields listed
  there are not renames to make casually; measure the live effect first.
- `docs/invariants.md` — rules the engine already keeps, each with the measurement that produced it and
  the check that enforces it. If you change one, change its entry in the same commit.
- `CONFIG.md` — every knob, which file holds it, what it moves.

## Checks

No CI. The battery is `tools/run-checks.py`; run it in this tree (mocks), in the deployment, and in
`inspection-watch`. Windows: use `python -X utf8` for anything that prints `⚠` or `❌`.
`test-functions` needs `node`; on a machine without it the battery skips it and says which binary is
missing — that skip is not a pass.

Every check states what it read: deployment config, example mocks, or a fixture. A check points its
engine children at a scratch site (`PT_SITE_DIR`) so it cannot write a live site's run report, lock,
state or corpus; and a probe that asks whether a process is running excludes itself.

## Naming

Engine and CLI: `papertrail`, `pt`. A site's name is its own (`Peace Paths` stays `Peace Paths`).
PyPI/npm names are taken by the hosted-syslog product; use `papertrail-tracker` / `papertrail-kit` /
`papertrail-core` / `papertrail-engine` if packaging ever happens.
