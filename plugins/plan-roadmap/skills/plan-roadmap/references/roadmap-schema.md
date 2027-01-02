# Roadmap v1 JSON Schema

Canonical roadmaps for `plan-roadmap` live inside a single fenced `json` block in a
public-safe GitHub issue with `"schema": "roadmap-v1"`.

## Top-level fields

| Field | Required | Type | Description |
| --- | --- | --- | --- |
| `schema` | Yes | string | Must be `"roadmap-v1"`. |
| `owner_repo` | Recommended | string | Default `"owner/repo"` used to expand short `repo` names. |
| `repos` | Optional | list of strings | Repository tokens shown as filter chips and color-coded badges. |
| `header` | Optional | object | Viewer title block (`page_title`, `title`, `subtitle`, `badges`). |
| `milestones` | Optional | list of objects | Progress rail nodes (`id`, `label`, `sub`, `state`). |
| `stages` | Yes | non-empty list | Ordered delivery stages (`id`, `code`, `title`, `subtitle`, `tag`, `accent`, `isMilestone`, `covers`, `items`). |
| `parked` | Optional | list of objects | Backlog items rendered in the collapsed Parked drawer. |
| `not_agreed` | Optional | list of objects | Explicitly rejected items rendered in the Parked drawer. |

## `header` and `badges`

- `page_title` (string): HTML `<title>` text (falls back to `title`).
- `title` (string): Main heading in the viewer header.
- `subtitle` (string): Supporting summary line below the heading.
- `badges` (list of objects): Each badge has `label` (string), optional `tone`
  (`"success"`, `"warning"`, `"error"`, `"primary"`, or `"muted"`), and optional `dot`
  (boolean).

## `milestones`

Each milestone object in `milestones` renders a node in the top progress rail:

- `id` (string): Matching stage `id` makes the milestone clickable to jump to that stage.
- `label` (string): Primary pill label.
- `sub` (string): Secondary sub-label.
- `state` (string): `"done"`, `"active"`, `"next"`, `"milestone"`, or `"optional"`.
  Stages whose items are all `done` are automatically promoted to `"done"`.

## `stages` and `items`

Each stage object in `stages` contains:

- `id` (string): Unique stage identifier.
- `code` (string): Short stage label (for example, `"Step 0"` or `"Ship 1"`).
- `title` (string), `subtitle` (string), `tag` (string): Stage heading, summary, and pill tag.
- `accent` (string): Safe CSS variable (`var(--chart-1)` through `var(--chart-6)`, or
  `var(--...)`) or hex color (`#RGB`, `#RRGGBB`, `#RRGGBBAA`).
- `isMilestone` (boolean, optional): Highlights major milestone stage borders.
- `covers` (list of strings, optional): Short scope chips shown on collapsed stage headers.
- `items` (list of objects): Workstreams and gates in this stage.

Each item object in `stages[].items` contains:

- `id` (string): Unique item identifier within the stage.
- `repo` (string): Short repo name (resolved under `owner_repo`) or `"owner/repo"`.
- `kind` (string): `"work"` or `"gate"`.
- `status` (string): `"planned"`, `"active"`, `"done"`, `"gate"`, or `"optional"`. Stages whose
  only remaining non-`"done"` items are optional (`status == "optional"` or `optional: true`) are
  skipped when `--next` picks `next_stage`, while their optional items are still surfaced
  separately in `skipped_optional_items`.
- `owners` (list of strings): Role or handle labels for owner filter chips.
- `title` (string), `summary` (string): Card heading and short description.
- `prereqs` (list of strings): Prerequisites displayed in the detail modal and `--next`.
- `acceptance` (list of strings): Acceptance criteria displayed in the detail modal.
- `refs` (list of objects): Linked GitHub issues and pull requests.

> **Important (`refs` shape):** Every entry in `refs` **must** be an object such as
> `{"n": 12}` (issue) or `{"n": 12, "pr": true}` (pull request), where `"n"` is a positive
> integer and `"pr"` is an optional boolean (default `false`). **Never** use bare integers
> like `[12]` — `validate_roadmap` rejects non-object `refs` entries with `TypeError`.

## `parked` and `not_agreed`

- `parked` entries: `{"repo": "core-app", "n": 99, "title": "...", "note": "...", "pr": false}`
  (`pr` optional).
- `not_agreed` entries: `{"repo": "core-app", "n": 88, "title": "...", "pr": false}`
  (`pr` optional).

## Minimal valid `roadmap-v1` example

```json
{
  "schema": "roadmap-v1",
  "owner_repo": "example-org/core-app",
  "repos": ["core-app", "tool-kit"],
  "header": {
    "page_title": "Example Delivery Roadmap",
    "title": "Example Cross-Repo Roadmap",
    "subtitle": "Minimal public-safe roadmap-v1 payload.",
    "badges": [
      {"label": "v1", "tone": "primary", "dot": true}
    ]
  },
  "milestones": [
    {"id": "step0", "label": "Step 0", "sub": "Foundation", "state": "active"},
    {"id": "ship1", "label": "Ship 1", "sub": "Release", "state": "next"}
  ],
  "stages": [
    {
      "id": "step0",
      "code": "Step 0",
      "title": "Foundation",
      "subtitle": "Land CI gate before feature work",
      "tag": "Now",
      "accent": "var(--chart-1)",
      "isMilestone": false,
      "covers": ["CI gate (#10)"],
      "items": [
        {
          "id": "ci-gate",
          "repo": "core-app",
          "kind": "work",
          "status": "active",
          "owners": ["Maintainer"],
          "title": "Land CI check workflow",
          "summary": "Merge PR #10 to enforce automated checks.",
          "refs": [
            {"n": 10, "pr": true},
            {"n": 11}
          ],
          "prereqs": ["Branch protection configured"],
          "acceptance": ["CI workflow passes on main"]
        }
      ]
    },
    {
      "id": "ship1",
      "code": "Ship 1",
      "title": "First Release",
      "subtitle": "Ship helper integration and release gate",
      "tag": "Next",
      "accent": "var(--chart-2)",
      "isMilestone": true,
      "covers": ["Helper (#5)", "Release gate"],
      "items": [
        {
          "id": "helper-sync",
          "repo": "tool-kit",
          "kind": "work",
          "status": "planned",
          "owners": ["Maintainer"],
          "title": "Publish helper integration",
          "summary": "Track issue #5 for cross-repo sync.",
          "refs": [
            {"n": 5}
          ],
          "prereqs": ["Step 0 complete"],
          "acceptance": ["Integration tests pass"]
        },
        {
          "id": "release-gate",
          "repo": "core-app",
          "kind": "gate",
          "status": "gate",
          "owners": ["Reviewer"],
          "title": "Pre-release sign-off",
          "summary": "Verify docs and checks before tagging.",
          "refs": [],
          "prereqs": ["All Ship 1 workstreams done"],
          "acceptance": ["Release checklist approved"]
        }
      ]
    }
  ],
  "parked": [
    {
      "repo": "core-app",
      "n": 99,
      "title": "Optional exporter plugin",
      "note": "Deferred until after Ship 1"
    }
  ],
  "not_agreed": [
    {
      "repo": "core-app",
      "n": 88,
      "title": "Rewrite history on shared branches"
    }
  ]
}
```
