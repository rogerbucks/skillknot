# Developing the research board app

The app ships as one file, `app/index.html`, because a Claude artifact is one page. It is **built**, not written: never edit `app/index.html` by hand.

## Layout

| Path | What lives there |
| --- | --- |
| `src/shell.html` | Page skeleton: header, tabs, side bar, dialog. Holds three markers the build fills. |
| `src/styles.css` | All styles. |
| `src/js/NN-name.js` | One concern per file, joined in name order inside one closure, so every file sees the others' functions. |
| `standard/SKILL.md` | The standard. The build embeds it, so the app and the repo cannot disagree. |
| `build.py` | `python3 build.py` writes `app/index.html`. `--check` fails if it is out of date. |
| `tests/` | Browser tests against the built app with a mock Claude runtime (`mock.js`). `node tests/run.js` compares each test's output with `tests/expected/`. The tests need Playwright and a Chrome: install Playwright, or set `PLAYWRIGHT_PATH` to its folder, and set `CHROME` to the browser's path if Playwright has none of its own. `--update` accepts new output; review the diff before committing it. |

## Module map (who owns what)

| Files | Area |
| --- | --- |
| 00 core, 02 state, 03 dialogs, 04 derived | Shared plumbing. Change with care: everything depends on them. |
| 01 standard data, 29 standard text | The standard's rules as data, and the full text view. |
| 05 Claude calls, 18 view claude, 40 actions | Search, verify, research passes, chat and its tools. |
| 06 pictures, 10-17 views | Overview, Master data, Research, Review, .Plan, .Rules, How it works. |
| 20 board, 22 minimap and tidy, 23 groups | The interactive Board. |
| 21 pages and containers, 25 page views, 30 spatial | Pages, containers and their views. |
| 24 comments, 28 people | Comments, mentions, presence. |
| 26 navigator, 32 sidebar | Navigator tab and the side bar. |
| 27 rules tools | Rule order, contradiction check, one-click fix. |
| 31 links | Links to other Claude artifacts, Docs and pages. |
| 36 model | The data model as data: kinds, verbs with meanings and inverses, mapping strengths, the get_model tool and relationship warnings (stream O). |
| 90 shell | Start-up, routing (hash), header wiring. |

## Working in parallel

1. One workstream, one branch, one PR. Keep each PR inside the files its stream owns.
2. Shared files (`00`-`04`, `90`, `styles.css`): add new code at the end of the file rather than editing in the middle, so merges stay clean.
3. `app/index.html` always conflicts between branches. Never merge it by hand: take either side, then run `python3 build.py` and commit.
4. Before pushing: `python3 build.py`, `node tests/run.js`, `python3 rebuild.py --check`, then the private-word scan.
5. Update the spec in the same PR: `SPEC.md` is the index, `spec/NN-area.md` holds each area. CI (`check_spec.py`) fails a PR that changes `src/` without touching the spec, unless a commit message says `[spec: no change]`. Cite a published standard where one applies and spell out only the exceptions.
6. Only one session publishes the live artifact, and only from `main` after a merge, so two threads never race on the artifact version.
