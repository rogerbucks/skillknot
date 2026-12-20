# Board behaviour

- Double-click or Add note: a note. Add link: a note that carries an https link and also records a source. Add item: an item.
- Drag anything to move it. Positions persist per container.
- Connect two boxes: item to item creates a relationship (`my link`); anything involving a note creates a board link (not a relationship).
- Shift-click to multi-select. With a selection: Group N selected, Tidy N selected.
- Groups: frame = bounding box of members (recursive through nested groups) plus padding; drawn largest first. Dragging a group moves every leaf. Dropping a box (or group) whose centre lands in a group frame moves it into the smallest such group; dropping it outside its group takes it out; a group left empty is deleted. A group never becomes a member of itself or its own subgroups. Grouping boxes that share a parent group nests the new group inside it. Ungroup lifts members into the parent group.
- Tidy up: hierarchy when there are contains or is-part-of relationships; a comparison grid when there are no relationships and more than 3 items; otherwise columns by kind with notes under their items. Undo restores the previous positions.
- Minimap with viewport rectangle; click to jump.
- Comments badge shows the count of unresolved comments.
- **Claude follows the board** (toggle, default on): each change becomes an event; after 4 s without further changes the strongest model reads the board and may derive items or questions from notes, placing them beside the note without moving anything the person placed. Derived items are `not checked`. Version, code and owner are filled only from what the note says.

**Planned (stream D), binding rules:** snap magnets (left, right, centre, top, bottom, edges, equal spacing) when moving or resizing; resizable boxes; inline editing that grows the box while typing, then restores the person's size; double-click an edge to fit content; containers fit their contents. Full rules, including drag-out per container type, the modifier keys and the open review questions: [BACKLOG.md](../BACKLOG.md), "Container fit and drag-out rules". Summary of the modifier keys: none = sensible default; Ctrl or Cmd = place exactly, no snapping, no membership change; Option or Alt = force the move (out of a table it becomes a board card pointing to the same record; no copy); Option+Shift = real copy marked "copy, not checked" with a link back and a drift warning; Shift = add to selection or constrain to one axis. Every drop that changes membership names the result in a toast with Undo. Dragging never deletes data.

## Standards that apply

Where a published standard covers a behaviour, it is cited here and only the exceptions are spelled out.

- Pointer input: W3C Pointer Events. Exceptions: none.
- Drag and drop and modifier keys: platform conventions (Apple Human Interface Guidelines; Windows desktop guidelines). Exceptions, chosen deliberately and to be confirmed with the owner: on macOS, Option-drag conventionally copies. Here Option forces a move and Option+Shift copies, because the data model discourages copies (one fact in one place). Ctrl or Cmd to suppress snapping follows common design-tool practice rather than a formal standard.
- Keyboard: WCAG 2.2 2.1.1 and 2.5.7. Planned: arrow keys move the selected box, and a "Move to..." menu, as the single-pointer alternative.
