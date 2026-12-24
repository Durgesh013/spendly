# Spec: Registration

## Overview
Make the existing registration page work. `GET /register` already renders a form, but
submitting it fails because the route does not accept `POST`. This step validates the
submitted details, stores a new user with a hashed password, and sends the visitor to the
sign-in page. It follows the database setup because it is the first feature to write real
user data, and it comes before login and logout (Step 3), which needs registered accounts
to authenticate. Registration does not sign the user in: sessions belong to Step 3.

## Depends on
- Step 1: Database setup (`users` table, `get_db()`, `init_db()`)

## Routes
- `POST /register` — validate the form, create the user, redirect to `/login` — public

The existing `GET /register` keeps its current behaviour. Both methods are handled by the
existing `register()` function.

| Case | Response |
|---|---|
| Valid details | 302 redirect to `url_for('login', registered=1)` |
| Invalid or missing field | Re-render `register.html` with `error`, status 400 |
| Email already registered | Re-render `register.html` with `error`, status 409 |

`GET /login` shows a success message when the `registered` query parameter is present.
`POST /login` is out of scope.

## Database changes
No database changes. The `users` table in `database/db.py` already has `name`, `email`
(`NOT NULL UNIQUE`), `password_hash` and `created_at`.

One new helper is needed in `database/db.py`:
- `create_user(name, email, password)` — hashes the password, inserts the user and returns
  the new id. It lets `sqlite3.IntegrityError` propagate when the email already exists.

## Templates
- **Create:** none
- **Modify:**
  - `templates/register.html` — change the form action to `url_for('register')`; refill
    `name` and `email` after an error (never the password); add `minlength="8"` to the
    password input
  - `templates/login.html` — show "Account created. Please sign in." when redirected from
    a successful registration

## Files to change
- `app.py` — accept `POST` in `register()`; pass the success flag from `login()`
- `database/db.py` — add `create_user()`
- `templates/register.html`
- `templates/login.html`
- `static/css/style.css` — add `.auth-success` next to the existing `.auth-error`

## Files to create
- `tests/test_registration.py` — tests for the cases in this spec, run against a temporary
  database rather than `expense_tracker.db`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- Keep all SQL in `database/db.py`, and close every connection
- Use `url_for()` for every internal link and form action touched in this step
- Validate on the server even though the form has HTML validation:
  - trim `name` and `email`; lowercase `email`
  - `name` must not be empty
  - `email` must have a basic `name@domain.tld` shape
  - `password` must be at least 8 characters and must not be trimmed
- Detect duplicates by catching `sqlite3.IntegrityError`, not only by checking first, so
  two simultaneous requests cannot cause a 500
- Never log, display or return the password or its hash
- Do not add sessions, a `secret_key`, or `POST /login`: they belong to Step 3
- Do not implement any other stub route

## Definition of done
- [ ] `GET /register` still shows the form at `http://localhost:5001/register`
- [ ] Submitting valid details redirects to `/login` and shows the success message
- [ ] Opening `/login` directly shows no success message
- [ ] The new row in `users` has the right name, a lowercase email and a hashed password
- [ ] Registering the same email again, including in different letter case, shows an
      "already registered" error and adds no row
- [ ] A blank or whitespace-only name shows an error and adds no row
- [ ] An invalid email sent without browser validation shows an error and adds no row
- [ ] A 7-character password shows an error; an 8-character one is accepted
- [ ] After an error, name and email stay filled in and the password is empty
- [ ] The existing demo user and expenses are unchanged
- [ ] `pytest` passes and does not modify `expense_tracker.db`
