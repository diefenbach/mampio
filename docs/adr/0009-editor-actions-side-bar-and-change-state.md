# 0009. Editor actions: side bar and change state

**Status:** Accepted, 2026-12-16 (branch `diefenbach/list-ui-sidebar`)

## Context

Every editor (recipe, shopping list, articles, departments) and the pages for a new recipe or list had their own
Save and Cancel buttons: above and below the form, a sticky footer, or a floating bar at the bottom of the screen.
On wide screens the buttons were far from the field being edited; on phones a fixed bar covered content even when
nothing had changed. Save looked the same whether or not there was anything to save, and Cancel left the page, so a
slip lost the draft. The detail pages of a list and a recipe had a third layout for their actions.

## Decision

One pattern for all editors and both detail pages:

- **From 992 px a side bar.** The page column becomes a grid of the content and a 10.5 rem column whose card stays
  sticky while scrolling. Editors include
  [`components/editor_side_actions.html`](https://github.com/diefenbach/mampio/blob/main/src/mampio/templates/mampio/components/editor_side_actions.html)
  (Save or Create, the editor's add buttons, Delete); the list and recipe detail pages show their existing action
  row in that column (`.editor-side-actions-slot`), the list with **Add item** first.
- **Change state.** [`editor-changes.js`](https://github.com/diefenbach/mampio/blob/main/src/mampio/static/mampio/editor-changes.js)
  compares the form with what the server rendered (`defaultValue`, row order, added and removed rows). Save is
  disabled and quiet until something changed. Cancel becomes **Discard**, shows only with changes, and reloads the
  editor in place through HTMX, locking it like a save. No button in the action area leaves the page; the back
  link above the form does, and it, a reload or closing the page ask only when there are changes.
- **Below 992 px a change pill.** With JavaScript the editors drop their static buttons; a bar with Discard and
  Save slides in at the bottom once something changed. Delete sits below the form.
- **Without JavaScript** the side bar (from 992 px) or the editors' own Save and Cancel (below) work as plain links
  and submit buttons.

## Alternatives considered

- **Static buttons above and below the form:** simple, but far from the field on long forms and always present.
- **A sticky footer or floating bar on every width:** keeps Save in reach, but covers content on phones and looks
  the same with or without changes.
- **A change bar at the top of the screen:** tried on a separate branch; it competed with the page header and
  duplicated the side bar's buttons on wide screens.

## Consequences

- Good: one place for actions on every editor and detail page; Save signals whether there is something to save;
  Discard cannot lose the page by accident.
- Good: the pattern is CSS and one small module; HTMX and the server-rendered forms stay unchanged.
- Bad: the side bar's add buttons repeat the editor's own ones (same accessible name), and a page needs the side
  bar's markup in two places (side bar and pill).
- Bad: below 992 px the actions are hidden until a change; a user who wants to leave uses the back link.
