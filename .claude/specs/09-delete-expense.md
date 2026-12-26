# Spec: Delete Expense

## Overview
Step 9 lets signed-in users permanently remove an expense they recorded by mistake.
`GET /expenses/<id>/delete` is a stub that returns a raw string, so a duplicate or unwanted
expense can currently be edited but never removed. This step replaces the stub with a
confirmation page showing the expense, deletes it only when the user confirms, and returns
to the profile page. It also adds a "Delete" link to each transaction. It follows editing
(Step 8), whose ownership check and expense ids in the transaction table it reuses, and it
completes the add, edit and delete set of expense routes. Deletion cannot be undone, so
requiring a confirmed `POST` is central to the step.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`)
- Step 3: Login and Logout (`session["user_id"]`, `_current_user()`)
- Step 5: Profile backend (the transaction table, summary stats and category breakdown)
- Step 7: Add expense (the success message on the profile page)
- Step 8: Edit expense (`get_expense()`, the "Actions" column, the `expense_id` URL converter)

## Routes
- `GET /expenses/<id>/delete` — show the expense and ask for confirmation — logged-in,
  owner only
- `POST /expenses/<id>/delete` — delete the expense, redirect to `/profile` — logged-in,
  owner only

Both methods are handled by the existing `delete_expense()` function, and the route keeps
the `expense_id` converter it already uses.

| Case | Response |
|---|---|
| `GET` or `POST`, signed out or account deleted | 302 to `url_for('login')`, nothing deleted |
| `GET` or `POST`, no such expense, or it belongs to another user | 404, nothing deleted |
| `GET`, own expense | 200, confirmation page, nothing deleted |
| `POST`, own expense | Delete, flash "Expense deleted.", 302 to `url_for('profile')` |

The cases are checked in this order. A missing expense and another user's expense give the
same 404, so responses do not reveal which ids exist.

## Database changes
No database changes. No other table references `expenses`, so deleting a row leaves nothing
behind.

One new helper is needed in `database/db.py`:
- `remove_expense(expense_id, user_id)` — deletes the expense and returns `True`, or `False`
  if no row matched. It is not called `delete_expense` because that is the name of the route
  function in `app.py`

## Templates
- **Create:**
  - `templates/delete_expense.html` — a confirmation page with the expense's amount,
    category, date and description, a warning that this cannot be undone, a "Delete expense"
    button that submits a `POST` form, and a "Cancel" link to the profile page
- **Modify:**
  - `templates/profile.html` — add a "Delete" link after "Edit" in the "Actions" column of
    every row

## Files to change
- `app.py` — replace the `delete_expense()` stub and move it below `edit_expense()`; remove
  the placeholder section, which is then empty
- `database/db.py` — add `remove_expense()`
- `templates/profile.html`
- `static/css/profile.css` — style the "Delete" link and the space between the two actions
- `tests/test_08-edit-expense.py` — rename `test_delete_stub_responds_and_deletes_nothing`,
  since the route is no longer a stub. Its assertions still hold
- `CLAUDE.md` — mark `GET /expenses/<id>/delete` as implemented, add the `POST` route, and
  add `delete_expense.css` to the architecture tree

## Files to create
- `templates/delete_expense.html`
- `static/css/delete_expense.css` — the expense details and the destructive button, only
  where `style.css` does not already provide the styles
- `tests/test_delete_expense.py` — tests for the cases in this spec, using the temporary
  database from `conftest.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values. Use `--danger` for the destructive button
- All templates extend `base.html`
- No inline styles, and `url_for()` for every internal link
- No JavaScript is needed, including `confirm()`: the confirmation page does that job
- Never delete on `GET`. Browsers and link previews may follow links on their own, and the
  `SameSite=Lax` session cookie is still sent when another site links here, but not when
  another site submits a `POST`
- `remove_expense()` must filter on `id` **and** `user_id` in the SQL. Do not delete by id
  alone after comparing owners in the route
- `user_id` must come from the signed-in user, never from the form or the URL
- Call `get_expense()` before deleting, for both methods. It already turns an id too large
  for SQLite into `None`, which must give a 404, not a 500
- Use `abort(404)` for a missing expense, including when `remove_expense()` returns `False`
  because the expense disappeared after it was checked
- Delete the row itself. Do not add a "deleted" flag or an undo feature
- Show the amount as on the profile page (`₹1,800.00`), the date as `08 Dec 2026`, and a
  missing description as "—", never as "None"
- Rely on Jinja2 autoescaping for the description — never use `|safe`
- Redirect after a successful `POST`
- Give each "Delete" link an accessible name that identifies its expense, as "Edit" does
- Keep "Edit" and "Delete" far enough apart to tap separately on a phone
- Display currency as ₹ — never £ or $
- Returning to a previously applied date filter after deleting is out of scope, as is
  deleting several expenses at once

## Definition of done
- [ ] Every row in Recent Transactions has a "Delete" link next to "Edit" that opens that
      expense's confirmation page
- [ ] The confirmation page shows the expense's amount, category, date and description, and
      says that deleting cannot be undone
- [ ] Opening the confirmation page, or refreshing it, deletes nothing
- [ ] "Cancel" returns to the profile page and deletes nothing
- [ ] Confirming redirects to `/profile` and shows "Expense deleted." once, not styled as an
      error
- [ ] The deleted expense is gone from Recent Transactions, and the total spent, transaction
      count, top category and category breakdown no longer include it
- [ ] Only the confirmed expense is deleted; all others are unchanged
- [ ] Refreshing the profile page after deleting deletes nothing else
- [ ] Deleting the only expense shows the profile page's empty messages, with no errors
- [ ] Opening or confirming the page while signed out redirects to `/login` and deletes
      nothing
- [ ] Opening or confirming the page for another user's expense gives a 404 and deletes
      nothing
- [ ] Confirming a second time, such as from another tab, gives a 404
- [ ] `/expenses/999999/delete` and `/expenses/99999999999999999999/delete` both give a 404
- [ ] After deleting, `/expenses/<id>/edit` for that expense gives a 404
- [ ] An expense without a description shows "—" on the confirmation page
- [ ] A description of `<script>alert(1)</script>` is shown as plain text on the
      confirmation page
- [ ] Adding and editing expenses still work exactly as before
- [ ] The confirmation page and the transaction list, including both actions, are usable at
      phone width with no sideways scrolling
- [ ] All existing tests still pass
