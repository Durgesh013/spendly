# Spec: Add Expense

## Overview
Step 7 lets signed-in users record their own expenses. `GET /expenses/add` is a stub that
returns a raw string, and until now the only expenses in the database are the demo user's
seed data, so every other account sees an empty profile page. This step replaces the stub
with a form, validates the submitted details, stores the expense against the signed-in user
and sends them to the profile page, where the summary stats, transaction list and category
breakdown already read from the database. It comes before editing and deleting (Steps 8 and
9), which need user-created expenses to act on.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`)
- Step 3: Login and Logout (`session["user_id"]`, `_current_user()`)
- Step 5: Profile backend (the profile page shows saved expenses)
- Step 6: Date filter (`_parse_date()`, and the flash messages on the profile page)

## Routes
- `GET /expenses/add` — show the add-expense form — logged-in
- `POST /expenses/add` — validate the form, save the expense, redirect to `/profile` — logged-in

Both methods are handled by the existing `add_expense()` function.

| Case | Response |
|---|---|
| `GET` or `POST`, signed out or account deleted | 302 to `url_for('login')`, nothing saved |
| `GET`, signed in | 200, empty form with today's date filled in |
| `POST`, valid details | Save, flash "Expense added.", 302 to `url_for('profile')` |
| `POST`, invalid or missing field | Re-render the form with `error` and the submitted values, status 400, nothing saved |

### Form fields

| Field | Rules | Error message |
|---|---|---|
| `amount` | Required. Digits with at most 2 decimal places, from 0.01 to 99,999,999.99 | "Please enter an amount between ₹0.01 and ₹99,999,999.99, with up to 2 decimal places." |
| `category` | Required. Exactly one of the seven categories | "Please choose a category." |
| `date` | Required. A valid `YYYY-MM-DD` date | "Please enter a valid date." |
| `description` | Optional. At most 200 characters after trimming | "Description must be 200 characters or fewer." |

Fields are checked in this order, and only the first error is shown. Future dates are
allowed, so upcoming bills can be recorded.

## Database changes
No database changes. The `expenses` table in `database/db.py` already has `user_id`,
`amount`, `category`, `date`, `description` and `created_at`.

Two additions are needed in `database/db.py`:
- `CATEGORIES` — a tuple of the allowed categories: Food, Transport, Bills, Health,
  Entertainment, Shopping, Other. These match the seed data and the existing badge and bar
  styles in `profile.css`.
- `create_expense(user_id, amount, category, expense_date, description)` — inserts the
  expense and returns the new id. It expects already validated values.

## Templates
- **Create:**
  - `templates/add_expense.html` — a form with amount, category (`<select>`), date and
    description, an "Add expense" button and a "Cancel" link to the profile page
- **Modify:**
  - `templates/profile.html`
    - Add an "Add expense" link to the "Recent Transactions" card, visible whether or not
      there are transactions
    - Show the "Expense added." message at the top of the page. The filter card currently
      prints every flashed message as an error, so it must show only its own messages

## Files to change
- `app.py` — replace the `add_expense()` stub and move it out of the placeholder section;
  add a validation helper alongside `_registration_error()`
- `database/db.py` — add `CATEGORIES` and `create_expense()`
- `templates/profile.html` — see Templates
- `static/css/profile.css` — style the "Add expense" link's position and the success message
- `CLAUDE.md` — mark `GET /expenses/add` and `POST /expenses/add` as implemented

## Files to create
- `templates/add_expense.html`
- `static/css/add_expense.css` — only for styles that `style.css` does not already provide
- `tests/test_add_expense.py` — tests for the cases in this spec, using the temporary
  database from `conftest.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- No inline styles, and `url_for()` for every internal link
- No JavaScript is needed
- `user_id` must come from the signed-in user, never from the form or the URL
- Check the session before reading the form, for both `GET` and `POST`
- Validate everything on the server. HTML attributes such as `required`, `min` and `step`
  are only a convenience
- Match the amount against a pattern before calling `float()`, which would otherwise accept
  `nan`, `inf` and `1e5`
- Validate `date` with the existing `_parse_date()`, and store the value it returns, so that
  dates always sort and filter correctly as text
- Store a blank description as `NULL`, not an empty string
- Rely on Jinja2 autoescaping for the description — never use `|safe`
- Build the category options from `CATEGORIES`, never a second hardcoded list
- Redirect after a successful `POST`, so refreshing does not add the expense twice
- Reuse the existing form styles (`.form-group`, `.form-input`, `.btn-submit`,
  `.auth-error`) before adding new ones
- Give every field a `<label>`, and the error message `role="alert"`
- Display currency as ₹ — never £ or $
- Do not implement the edit or delete stubs (Steps 8 and 9)

## Definition of done
- [ ] Visiting `/expenses/add` while signed out redirects to `/login`
- [ ] Submitting the form while signed out redirects to `/login` and saves nothing
- [ ] Visiting `/expenses/add` while signed in shows the form with today's date filled in
      and all seven categories to choose from
- [ ] The profile page has an "Add expense" link that opens the form, including for a new
      user with no transactions
- [ ] Submitting valid details redirects to `/profile` and shows "Expense added." once,
      not styled as an error
- [ ] A new expense dated today appears in Recent Transactions, and the total spent,
      transaction count and category breakdown all include it
- [ ] Refreshing the profile page after adding an expense does not add it again
- [ ] An empty, zero, negative, non-numeric, `nan`, `inf`, `1e5`, `10.555` or `100000000`
      amount is rejected with the amount error
- [ ] A missing category, or one not in the list, is rejected with the category error
- [ ] A missing or impossible date such as `2026-02-30` is rejected with the date error
- [ ] A description longer than 200 characters is rejected
- [ ] After any error, the status is 400, nothing is saved and the form keeps what was typed
- [ ] An expense without a description is saved and shown as "—"
- [ ] A description of `<script>alert(1)</script>` is shown as plain text
- [ ] An expense added by one user never appears on another user's profile
- [ ] An invalid date range on the profile page still shows its error in the filter card
- [ ] The form is usable at phone width with no sideways scrolling
- [ ] All existing tests still pass
