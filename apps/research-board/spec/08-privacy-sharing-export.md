# Privacy, sharing and export

- Today: data lives in the app's own store, shared with anyone the owner shares the app with. Copy report leaves out .Plan, .Rules and Review. Pages whose names start with `.` are internal.
- **Planned (stream P, High):** each person's workspaces live in private per-user storage, invisible to everyone else including the owner. Only what a person explicitly shares (a workspace, published pages, a page, a container, an element or a linked artifact) goes to a shared area. Sharing to named people uses a separate instance of the app per sharing need, synced through a live embed; the owner names the people with the platform's Share control. Existing data is migrated.
- **Planned (stream E):** export a page, container, selection or the public snapshot as Markdown, HTML or CSV; send to the device share sheet (including Apple Notes); integrations through the viewer's own connectors. Exports obey stream P's sharing rules.
- **Planned (stream F):** split and merge workspaces, with a preview, cross-workspace relationship decisions, duplicate flags and Undo.
- People: presence (who is here now) and names on notes and comments.
- Links to other artifacts: a source or board note may point to another Claude artifact or Doc; it can be shown live, view-only, in a dialog. Each viewer needs their own access.

## Standards that apply

Where a published standard covers a behaviour, it is cited here and only the exceptions are spelled out.

- Export formats (planned): Markdown as GitHub Flavored Markdown (CommonMark based), CSV as RFC 4180, HTML as the HTML Living Standard. Share sheet: W3C Web Share API.
- Privacy: no formal standard. The model follows data minimisation: private by default, sharing is explicit and per item.
