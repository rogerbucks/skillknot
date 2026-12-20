# Privacy, sharing and export

- Today: data lives in the app's own store, shared with anyone the owner shares the app with. Copy report leaves out .Plan, .Rules and Review. Pages whose names start with `.` are internal.
- **Planned (stream P, High):** each person's workspaces live in private per-user storage, invisible to everyone else including the owner. Only what a person explicitly shares (a workspace, published pages, a page, a container, an element or a linked artifact) goes to a shared area. Sharing to named people uses a separate instance of the app per sharing need, synced through a live embed; the owner names the people with the platform's Share control. Existing data is migrated.
- **Export (stream E, built: files, share sheet, copy).** Export is offered from the Overview (whole workspace), each page (Export page) and each container on a page (Export). What is exported:
  - Workspace: the public snapshot only. Title, export date, as-of date, standard version, count line, the who/what/when/where/why/how cells that are set, items by kind (name and code, kind, trust status, owner/version/date), relationships with their status, publishable page names, answered findings with their status, sources. It leaves out .Plan, .Rules, Review and every page whose name starts with `.`.
  - Page: each container on the page (items table, relationships among them, notes with their links; a Kanban as stage, priority, action). An internal page says so at the top.
  - Container: its items table and relationships.
  - Every row carries its trust status, so nothing reads as official unless it is.
- Formats: Markdown (`.md`), a standalone web page (`.html`, all values escaped), and CSV (`.csv`, every table in the export, header row from the first). Built once as blocks (heading, paragraph, list, table) and rendered three ways, so the formats always agree.
- Saving uses the platform's download capability: the viewer confirms each file. On the Claude iPhone app this opens the share sheet. If saving is unavailable or fails, the content is shown in a copy box instead. A declined save does nothing.
- Share... uses the device share sheet with the export as plain text (Notes, Mail, Messages). To add to a shared Apple Note, pick Notes, then the shared note. If the sheet is blocked inside the frame, the copy box opens instead.
- Copy as text opens the copy box with the plain-text export.
- **Planned (stream E, next):** a local Apple Notes server through the Claude desktop app, and the viewer's own connectors (Google Docs or Drive, Microsoft 365, Fastmail notes, Slack). Once stream P lands, exports obey its sharing rules: private items never leave by export.
- **Planned (stream F):** split and merge workspaces, with a preview, cross-workspace relationship decisions, duplicate flags and Undo.
- People: presence (who is here now) and names on notes and comments.
- Links to other artifacts: a source or board note may point to another Claude artifact or Doc; it can be shown live, view-only, in a dialog. Each viewer needs their own access.

## Standards that apply

Where a published standard covers a behaviour, it is cited here and only the exceptions are spelled out.

- Export formats: Markdown as GitHub Flavored Markdown (tables with `|` escaped), CSV as RFC 4180 (CRLF line ends, fields with comma, quote or line break are quoted), HTML as the HTML Living Standard. Share sheet: W3C Web Share API Level 2 (text only, no files yet). Exception: the HTML export embeds a small style block so it reads well on its own.
- Privacy: no formal standard. The model follows data minimisation: private by default, sharing is explicit and per item.
