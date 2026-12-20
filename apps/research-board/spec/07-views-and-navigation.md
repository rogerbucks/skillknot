# Views and navigation

| View | Behaviour |
| --- | --- |
| Overview | Title, readiness badge, count line (`Checked X of Y items, Z not checked`), research loop picture, who/what/when/where/why/how strip, as-of block, relationship map. |
| Navigator | Filter box. Sections: For you (unresolved comments that mention me), Workspaces, Pages (indented tree), Publishable pages, Containers, Elements, and, when filtering, Other workspaces (matches in every other workspace; clicking switches workspace and opens it). |
| Board | Interactive canvas (section 6). |
| Pages | Page tree, page form, each page's containers with a per-page "Show as" view choice. |
| Containers | Every container, its kind, what it holds, the pages that show it, and its visibility. |
| Master data | One table per item kind; edit, verify, confirm. |
| Research | Question queue (orange, cap 12), run one or all (4 at a time), sources, linked artifacts. |
| Ask Claude | Chat with tools (section 10), plus autopilot. |
| Review | Gate checks, adversarial review with tests. |
| .Plan | The work queue; table and Kanban. |
| .Rules | Standard rules plus workspace rules, reading order, contradiction check, one-click fix. |
| How it works | The full standard, searchable. |

A side bar (Navigator) shows on wide screens and as a drawer on narrow ones: filter, Focus (dims non-matching boxes on the board), workspaces, a board minimap (click to jump), page tree, containers. **Planned (stream B):** always-on tree, auto-minimise, orientation-aware placement. **Planned (stream A):** browser back and forward through views, pages, containers and selection.

The layout is responsive with no horizontal page scroll at phone (390 px), tablet and desktop widths.

## Standards that apply

Where a published standard covers a behaviour, it is cited here and only the exceptions are spelled out.

- Navigation tree: WAI-ARIA Authoring Practices, Tree View pattern. Exceptions (gaps): the side bar is a nested list of links today, without `role="tree"`, arrow-key movement or type-ahead. Stream B owns closing this gap.
- View tabs: links with `aria-current="page"`, not the ARIA Tabs pattern, because each view has its own URL.
- Back and forward: HTML Living Standard session history (History API, URL fragment). Planned in stream A.
- Responsive layout: CSS media queries at 700 px and 1100 px. Exceptions: none.
