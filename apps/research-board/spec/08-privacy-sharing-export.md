# Privacy, sharing and export

- **Private by default.** Each person's records live in their own private store, which nobody else can read, the app owner included. Copy report leaves out .Plan, .Rules and Review. Pages whose names start with `.` are internal.
- **Sharing inside the app (Share button in the header).** The button names where the current workspace lives: Private, Partly shared or Shared. Its owner can share the whole workspace, or chosen pages, containers, elements, notes and linked artifacts, with everyone who can open this copy of the app. Sharing moves records to the shared store; it never copies them. A page takes its containers with it; a container takes its notes, links, placed elements and their layout; comments follow their targets. A workspace shared in part shows others its name and the shared parts only. Make private again (whole workspace) or unticking a part moves records back. Only the person who shared a workspace can make it private again. Inside one app, who sees shared records follows the app's own sharing (roles), not named people.
- **Sharing with named people.** A separate copy of the app per sharing need, which the owner shares from claude.ai with the people they choose. The app cannot create the copy itself (no page capability creates artifacts): the Share dialog copies a request for Claude, then stores the copy's link. Send workspace to the copy embeds the copy live and sends the workspace in batches; the copy saves them into its shared store, acknowledges each batch, and on the last one removes what the source no longer holds. A copy accepts a sync only when its viewer is the copy's owner. Changes made in the copy do not flow back.
- **Old data.** Records saved before private storage sit in the old store, readable by everyone the app is shared with. The app owner sees a banner with one button that moves them into the owner's private store (write the new copy, then delete the old).
- **Planned (stream E):** export a page, container, selection or the public snapshot as Markdown, HTML or CSV; send to the device share sheet (including Apple Notes); integrations through the viewer's own connectors. Exports obey the sharing rules above.
- **Planned (stream F):** split and merge workspaces, with a preview, cross-workspace relationship decisions, duplicate flags and Undo.
- People: presence (who is here now) and names on notes and comments.
- Links to other artifacts: a source or board note may point to another Claude artifact or Doc; it can be shown live, view-only, in a dialog. Each viewer needs their own access.

## Standards that apply

Where a published standard covers a behaviour, it is cited here and only the exceptions are spelled out.

- Export formats (planned): Markdown as GitHub Flavored Markdown (CommonMark based), CSV as RFC 4180, HTML as the HTML Living Standard. Share sheet: W3C Web Share API.
- Privacy: no formal standard. The model follows data minimisation (GDPR Article 25, data protection by default): private by default, sharing is explicit and per item.
- Embedding the shared copy: the Claude artifact embed contract (input, onInput, emit). Exception: delivery is acknowledged per batch by the app itself, since the contract does not confirm delivery.
