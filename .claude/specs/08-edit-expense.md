# Spec: Edit Expense

## Overview
Step 8 lets signed-in users correct expenses they have already recorded.
`GET /expenses/<id>/edit` is a stub that returns a raw string, so a mistyped amount or wrong
category is currently permanent. This step replaces the stub with a form filled in with the
saved details, validates changes with the same rules as adding an expense, updates the row
and returns to the profile page. It also adds an "Edit" link to each transaction, which
means the transaction query must return expense ids. It follows adding expenses (Step 7),
whose form and validation it reuses, and comes before deleting (Step 9), which needs the
same ownership check. This is the first route that takes a record id from the URL, so making
sure users can only reach their own expenses is central to the step.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`)
- Step 3: Login and Logout (`session["user_id"]`, `_current_user()`)
- Step 5: Profile backend (`get_recent_transactions()` and the transaction table)
- Step 7: Add expense (`CATEGORIES`, `_expense_error()`, the form, the success message)

## Routes
- `GET /expenses/<int:id>/edit` — show the form with the saved details — logged-in, owner only
- `POST /expenses/<int:id>/edit` — validate the form, update the expense, redirect to
  `/profile` — logged-in, owner only

Both methods are handled by the existing `edit_expense()` function.

| Case | Response |
|---|---|
| `GET` or `POST`, signed out or account deleted | 302 to `url_for('login')`, nothing changed |
| `GET` or `POST`, no such expense, or it belongs to another user | 404, nothing changed |
| `GET`, own expense | 200, form filled in with the saved details |
| `POST`, valid details | Update, flash "Expense updated.", 302 to `url_for('profile')` |
| `POST`, invalid or missing field | Re-render the form with `error` and the submitted values, status 400, nothing changed |

The cases are checked in this order. A missing expense and another user's expense give the
same 404, so responses do not reveal which ids exist.

The fields, rules and error messages are exactly those in `07-add-expense.md`.

## Database changes
No database changes. The `expenses` table in `database/db.py` already has every column
needed, and there is no `updated_at` column to maintain.

Two new helpers are needed in `database/db.py`:
- `get_expense(expense_id, user_id)` — returns the expense's `id`, `amount`, `category`,
  `date` and `description`, or `None` if it does not exist or belongs to another user
- `update_expense(expense_id, user_id, amount, category, expense_date, description)` —
  updates the expense and returns `True`, or `False` if no row matched. It expects already
  validated values, like `create_expense()`

One change is needed in `database/queries.py`:
- `get_recent_transactions()` — also return each expense's `id`

## Templates
- **Create:**
  - `templates/edit_expense.html` — the form, with a "Save changes" button and a "Cancel"
    link to the profile page
  - `templates/_expense_fields.html` — the four form fields, moved out of
    `add_expense.html` so that both pages share them
- **Modify:**
  - `templates/add_expense.html` — include `_expense_fields.html`; the page must look and
    behave as before
  - `templates/profile.html` — add an "Edit" link to every row of the transaction table,
    in a new last column

## Files to change
- `app.py` — replace the `edit_expense()` stub and move it out of the placeholder section;
  share the code that reads the submitted form with `add_expense()`
- `database/db.py` — add `get_expense()` and `update_expense()`
- `database/queries.py` — return `id` from `get_recent_transactions()`
- `templates/add_expense.html`
- `templates/profile.html`
- `static/css/profile.css` — style the "Edit" link, and give it a place in the phone layout,
  where each row is a grid with named areas
- `CLAUDE.md` — mark `GET /expenses/<id>/edit` as implemented and add the `POST` route

## Files to create
- `templates/edit_expense.html`
- `templates/_expense_fields.html`
- `tests/test_edit_expense.py` — tests for the cases in this spec, using the temporary
  database from `conftest.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html` (`_expense_fields.html` is a partial, not a page)
- No inline styles, and `url_for()` for every internal link
- No JavaScript is needed
- Both `get_expense()` and `update_expense()` must filter on `id` **and** `user_id` in the
  SQL. Do not fetch by id alone and compare owners in the route
- `user_id` must come from the signed-in user, never from the form or the URL
- Use `abort(404)` for a missing expense, including when `update_expense()` returns `False`
  because the expense disappeared after it was checked
- An id too large for SQLite's 64-bit integers raises `OverflowError` in `sqlite3`. It must
  give a 404, not a 500
- Reuse `_expense_error()` and `_parse_date()`. Do not copy the validation rules
- Fill in the amount with exactly 2 decimal places (`450.00`), so that no saved amount
  appears in a form such as `1e-05` or `450.0`
- Show a `NULL` description as an empty field, never as "None", and store a blank one as
  `NULL`
- After an error, show the submitted values, not the saved ones
- Never change `id`, `user_id` or `created_at`
- Rely on Jinja2 autoescaping for the description — never use `|safe`
- Redirect after a successful `POST`
- Give each "Edit" link an accessible name that identifies its expense, and the new column
  a header that screen readers can read
- Display currency as ₹ — never £ or $
- Returning to a previously applied date filter after saving is out of scope
- Do not implement the delete stub (Step 9)

## Definition of done
- [ ] Every row in Recent Transactions has an "Edit" link that opens that expense's form
- [ ] The form shows the saved amount with 2 decimal places, and the saved category, date
      and description
- [ ] An expense without a description opens with an empty description field
- [ ] Changing all four fields and saving redirects to `/profile` and shows "Expense
      updated." once, not styled as an error
- [ ] The changed expense shows its new details, and the total spent, top category and
      category breakdown reflect them, while the transaction count stays the same
- [ ] Saving without changing anything succeeds and leaves the details as they were
- [ ] Clearing the description saves it, and the profile page shows "—"
- [ ] "Cancel" returns to the profile page and changes nothing
- [ ] Opening or submitting the form while signed out redirects to `/login` and changes
      nothing
- [ ] Opening or submitting the form for another user's expense gives a 404 and changes
      nothing
- [ ] `/expenses/999999/edit` and `/expenses/99999999999999999999/edit` both give a 404
- [ ] Each invalid amount, category, date and description listed in `07-add-expense.md` is
      rejected with the same message and status 400, the saved expense is unchanged, and the
      form keeps what was typed
- [ ] A description of `<script>alert(1)</script>` is shown as plain text in the form and on
      the profile page
- [ ] Adding an expense still works exactly as before
- [ ] The form and the transaction list, including "Edit", are usable at phone width with no
      sideways scrolling
- [ ] `/expenses/<id>/delete` behaves as before
- [ ] All existing tests still pass
