# papertrail — the engine

This directory is the **engine**: a general tool that reads feeds about a subject, asks a local model what
matters, and builds and publishes a site that says so. It is not a site. Nothing in this tree describes one
subject, one operator's sources, one model name, or one deployment's infrastructure.

This is also its own pi project. Open engine work in this folder; a session opened in a site checkout
treats these files as read-only and gets the engine to that site by bumping a pin.

## The layout, and who owns what

| path | what it is | tracked by |
|---|---|---|
| `ai-analyze-prod.py`, `pt.py`, `functions/`, `app/` (template with `{{markers}}`), `tools/` | the engine, authored here | this repository |
| `CONTRACT.md`, `CONFIG.md`, `docs/invariants.md`, `README.md` | engine prose, authored here | this repository |
| *(no `START-HERE.md` here)* | a site's `START-HERE.md` is **generated into the site** by `pt new`/`pt wizard` from the answers that run just took — it is not authored in the engine, and there is nothing to read at this path | written into the site |
| `*.example.json`, `site.example.json` | the mocks a fresh clone runs the battery against | this repository |
| `examples/<slug>/` | the editorial recipe of a real site — its `site.json`, `categories.json`, `rss-feeds.json`, `prompts.json` — so a stranger can see what a site consists of. **The engine's own: it is never vendored into a site**, and a bump takes back what pins up to v0.9.30 left there | this repository |
| `sites/<slug>/` | **real site checkouts inside the engine tree.** `pt new`/`pt wizard` scaffold an *engine-local* site here: no `.git`, no `ENGINE.lock`, and this repository ignores `sites/`, so nothing in it is versioned until it is vendored. `tools/papertrail-vendor.py --dest sites/<slug>` turns one into its own git repository carrying a pinned copy of the engine — `inspection-watch` is that, and lives here | ignored by this repository, tracked by its own once vendored |
| `corpus/articles.sqlite`, `.locks/`, `.state/` | engine-checkout runtime state (the fetch corpus is shared by every site run from this checkout) | never tracked |

Two repository-level facts about that layout, because both are easy to get wrong:

- The outer repository **ignores `sites/`**. Two git repositories cannot track the same files; a nested site
  is a repository, and its engine copy is committed *there*, not here.
- A directory carrying `ENGINE.lock` is a **pinned copy, not the engine**. `is_engine()` says so, and that
  is what stops a site from answering engine questions about itself — the mistake that once made a bump
  resolve an engine tag against the site's own history and fail with "v0.9.26 does not resolve to a commit
  in `<the site>`".

## The one rule

**Engine code is edited here, in a site checkout never.** A site receives the engine as a copy pinned at a
tag and updates by bumping that pin:

```bash
cd "<site checkout>"
python -X utf8 tools/papertrail-vendor.py --dest . --revendor --tag vX.Y.Z   # engine found automatically
python -X utf8 tools/run-checks.py                                          # then commit ENGINE.lock
```

The engine is found without being named, in both layouts: walking up from a site inside this checkout
(`sites/<slug>`), or the `papertrail` checkout beside a site that stands beside us (`peace-paths`). Name
`--engine <path>` (or `PT_ENGINE_CHECKOUT`) only when the engine is elsewhere. One exception: a site whose
pinned copy predates **v0.9.24** cannot walk up, so its first bump to a newer tag needs `--engine` once.
A bump that cannot find its tag now prints the tags it does have, and names the checkout where the wanted
one lives.

`--revendor` asks whose change each file is: engine-only changes land; files both sides changed are left
with a `.new` beside them; files only the site changed are left alone; `app/`, `README.md`, `.gitignore`
and `AGENTS.md` belong to the site and are never overwritten, and a file is removed from a site only if it
is on the named take-back list. A site repo never fetches the engine at run time: the version it runs is
the version it committed, and `tools/check-pin.py` proves that sentence against the bytes on disk (it also
descends into nested sites, so one run answers for both layouts).

Engine **instructions** are not code: this `AGENTS.md` is never vendored into a site, and a site's own
`AGENTS.md` is its own to write. Engine **prose** (`README.md`, `CONTRACT.md`, `docs/invariants.md`) is
authored here too — the export tool refuses to copy it out of a pinned site, because a site's copy is a
rendering of ours, not a source.

## Read the seam before anything else

`SEAM.md` is the protocol between this engine and the sites that vendor it. **At the start of a session here, read the newest rows of its change log**, and if you are about to change anything in the *Surfaces that must not move silently* table, write a change-log row in the same commit — `tools/check-pin.py` refuses a release that has no row. Each site keeps its own half in its `SEAM-SITE.md`; this repository never answers that file for a site, and `tools/check-pin.py` inside a site refuses one that is stale or unanswered.

## What this project owns

A site repository is about one subject: its page, its data, its wording, its diary. Everything below is
**this** project's business and a site repo must not carry it, plan it or fix it:

- **The engine** — pipeline, `pt.py`, Functions, template frontend, checks, `*.example.*` configs,
  `CONTRACT.md`, `CONFIG.md`, `docs/invariants.md`, and the release tags sites pin.
- **`sites/inspection-watch/` — the worked second site.** It lives in this checkout and is handled here: its
  pinned engine copy is bumped from here, its battery runs here, and when its content is wrong the fix is made
  here. It was fixed here on 2026-12-06 for exactly that reason (`categories.json`: 16 tracker stages had been
  written as the `repr` of a model's stage object instead of labels — a site's editorial file, edited in the
  project that owns the engine that produced it). Its editorial recipe is mirrored into
  `examples/inspection-watch/`, and the two are kept in step by hand: the copy is the recipe, this is the site.
  Whether it ever gets published is decided **here** too, and the answer today is no — see "Naming and
  publishing".
- **The roadmap** (`PLAN.md`) and the superseded plans and runbooks (`docs/history/`). A site repository holds
  a diary (`AUDIT-*.md`), not a roadmap. When a change in a site seems to require a roadmap decision, that is
  a sign the decision belongs here.
- **Anything that affects more than one site at once**: the payload contract and its headers
  (`X-Papertrail-Data` is the declared name; the older `X-Peace-Paths-Data` is a per-site switch that the
  payload carries), KV key names, the shared fetch corpus, the endpoint queue, translation caching, the fetch
  user-agent. A site can configure these through `site.json`; it cannot decide them.

The reciprocal rule, stated where a site's agent will read it: `projects/peace-paths/AGENTS.md` says it does
not handle the engine, other sites, the example site, the roadmap or the engine's release tags. Keep that
statement true when this tree's layout changes.

## Release flow

1. Change the engine here. Bump `SCRIPT_VERSION` in `ai-analyze-prod.py` with a suffix that says what the
   release fixes (`3.14.7-a-long-stage-still-beats`).
2. `python -X utf8 tools/run-checks.py` **here**. A clone of this tree has no site config, so the battery
   must pass against the `.example` mocks and must say loudly which checks skipped and why.
3. `git tag -a vX.Y.Z`, push `main` and the tag.
4. Re-vendor every site, run that site's battery, commit the pin bump in that site. The two sites today are
   `sites/inspection-watch` (nested, local only) and `../peace-paths` (live, pushes to GitHub, and the
   update server deploys it).
4b. **A pin bump is not a deployment until the deployment ref exists.** Each site carries `DEPLOY_REF` (the
    vendor tool writes it beside `ENGINE.lock`) naming a tag like `deploy/v0.9.35`; the update machine checks
    that tag out rather than following a branch, and `tools/check-pin.py` fails the site while the tag is
    missing, unpushed, or points at a commit with a different pin. So the last step of a bump in a site with a
    remote is `git tag "$(cat DEPLOY_REF)" && git push origin "$(cat DEPLOY_REF)"`. The reason is measured, not
    theoretical: the deployment repository ran a day behind the pin its own working tree recorded, because the
    bump was committed locally and never pushed, and both batteries were green — each reading its own tree.
5. Batteries for different trees may run at the same moment — they do, routinely. Scratch is per process
   (`mkdtemp`, or a pid in the filename), so one machine's two runs cannot delete each other's fixtures.

## Writing a commit message

Write it to a file with a **quoted** heredoc and commit with `-F`:

```bash
MSG="$(mktemp --suffix=.txt)"
cat > "$MSG" <<'MSGEOF'
a sentence with `backticks`, $(parentheses) and "quotes" is safe here
MSGEOF
git commit -F "$MSG"
```

Never assemble a message with `printf '%s\n' "text containing `backticks`"`: the shell runs those
backticks as command substitution before git sees a character of it. Measured on 2026-12-04: two
pin-bump messages shipped with holes exactly where the paths had been — "its ignore rules match , , and
wherever they appear" — and one of them was already pushed, where the only honest remedies are a
follow-up commit or a line in the audit log, never a rewrite of a branch the update server
fast-forwards from.

## Writing to a file in this tree

Patch scripts here build the whole new text first, write it to `<file>.patched-tmp`, re-read it, and only
then `os.replace` — and print the line count before and after. One that opened its target for writing
before the text existed truncated `tools/papertrail-vendor.py` to zero bytes; git had it back, but the
rule exists now because the alternative is a silently empty engine file.

## What belongs here, and what does not

- **Here:** the pipeline, `pt.py`, the Pages Functions, the frontend template with `{{markers}}`, the
  example mocks, the checks, the contract and the invariants.
- **Never here:** a subject's feeds, categories, keywords, vocabulary bans, prompts carrying editorial
  policy, model names, KV namespace ids, LAN addresses, a site's brand or fonts, and runtime state
  (`app/data.json`, `.state/`, `corpus/`, `staging/`, `.locks/`).
- A site's identity is `site.json` **in the site repo**; the published payload carries `meta` so the
  Functions and the frontend can read who the site is and where it lives.
- `examples/` is the one place a real site's editorial files are shown, and they are shown as a recipe: no
  runtime state, no pinned copies, no secrets. It is also `ENGINE_ONLY_PREFIXES` in the vendoring tool:
  documentation about *one* site must not land inside *another* site, where that site's own ignore rules
  would hide most of it from git.

## Read before changing behaviour

- `CONTRACT.md` — what a site feeds the engine and what the engine publishes. Fields listed there are not
  renames to make casually; measure the live effect first. A wire rename ships as a switch the payload
  carries, never as one side changed at a time.
- `docs/invariants.md` — the rules the engine already keeps, each with the measurement that produced it and
  the check that enforces it. Change one, change its entry in the same commit.
- `CONFIG.md` — every knob, which file holds it, what it moves.
- `examples/inspection-watch/README.md` — how a second site was actually built, in order, and what had to be
  edited by hand afterwards.

## Checks

No CI. The battery is `tools/run-checks.py`: run it here (mocks), in `sites/inspection-watch`, and in
`../peace-paths`. Windows: `python -X utf8` for anything printing `⚠` or `❌`. `test-functions` needs
`node`; where `node` is missing the battery skips and names the binary — a skip is not a pass. A check
states what it read (deployment config, mocks, or a fixture), points its engine children at a scratch site
through `PT_SITE_DIR` so it cannot write a live site's run report, lock, state or corpus, and a probe that
asks whether a process is alive excludes itself. `check-admin` and `check-export` are a deployment's own
tooling: the engine battery lists them as absent rather than failing them.

## Naming and publishing

Engine and CLI: `papertrail`, `pt`. A site's name is its own (`Peace Paths` stays `Peace Paths`). PyPI/npm
names are taken by the hosted-syslog product; if packaging ever happens use `papertrail-tracker` /
`papertrail-kit` / `papertrail-core` / `papertrail-engine`.

Deploys stay git-integrated. `papertrail.pages.dev` is already someone else's Pages project, so a new site
published from this engine is `papertrail-<slug>.pages.dev` or a custom domain — and a Pages project that
starts git-integrated can never become Direct Upload. The example site is unpublished on purpose: publishing
one needs its own GitHub repository, its own KV namespace (keys are not namespaced by site), a Pages project,
and a decision about how `pt build`'s rendered tree reaches a git-integrated build.
