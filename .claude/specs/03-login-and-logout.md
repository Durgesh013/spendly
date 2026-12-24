# Spec: Login and Logout

## Overview
Let registered users sign in and out. `GET /login` already renders a form, but submitting
it fails because the route does not accept `POST`, and `GET /logout` is a stub that returns
a raw string. This step checks the submitted credentials against the `users` table, keeps
the signed-in user's id in Flask's signed session cookie, clears it on logout, and makes
the navbar reflect the current state. It follows registration (Step 2), which creates the
accounts, and comes before the profile page (Step 4) and the expense routes (Steps 7–9),
which all need to know who is signed in.

## Depends on
- Step 1: Database setup (`users` table, `get_db()`)
- Step 2: Registration (`create_user()`, hashed passwords, lowercased emails)

## Routes
- `POST /login` — check credentials, start the session, redirect to `/` — public
- `GET /logout` — clear the session, redirect to `/` — public (harmless when signed out)

The existing `GET /login` keeps its current behaviour for signed-out visitors, including
the "Account created" message. Both methods are handled by the existing `login()` function.

| Case | Response |
|---|---|
| `POST /login`, valid credentials | Set `session["user_id"]`, 302 to `url_for('landing')` |
| `POST /login`, blank email or password | Re-render `login.html` with "Please enter your email and password.", status 400 |
| `POST /login`, unknown email or wrong password | Re-render `login.html` with "Invalid email or password.", status 401 |
| `GET /login`, already signed in | 302 to `url_for('landing')` |
| `GET` or `POST /register`, already signed in | 302 to `url_for('landing')`, no account created |
| `GET /logout`, signed in or not | Clear the session, 302 to `url_for('landing')` |

Login redirects to the landing page because `/profile` is still a stub. Step 4 can change
the destination.

## Database changes
No database changes. The `users` table in `database/db.py` already has every column needed.

Two new helpers are needed in `database/db.py`:
- `authenticate_user(email, password)` — returns the user's id if the email exists and the
  password matches its hash, otherwise `None`. It expects an already trimmed, lowercased
  email, like `create_user()`.
- `get_user_by_id(user_id)` — returns the user's `id`, `name` and `email`, or `None`. It
  must not select `password_hash`.

## Templates
- **Create:** none
- **Modify:**
  - `templates/login.html` — refill `email` after an error (never the password)
  - `templates/base.html` — signed out: keep "Sign in" and "Get started"; signed in: show
    the user's name and a "Sign out" link to `url_for('logout')`
  - `templates/landing.html` — hide the "Start tracking free", "Sign in" and "Create free
    account" links when signed in

## Files to change
- `app.py` — configure `secret_key`; accept `POST` in `login()`; implement `logout()` and
  move it out of the placeholder section; make the current user available to templates
- `database/db.py` — add `authenticate_user()` and `get_user_by_id()`
- `templates/login.html`
- `templates/base.html`
- `templates/landing.html`
- `static/css/style.css` — style the user's name in the navbar
- `CLAUDE.md` — mark `/logout` as implemented and list `POST /login` in the route table

## Files to create
- `tests/test_login_logout.py` — tests for the cases in this spec, using the same `app` and
  `client` fixtures as `tests/test_registration.py`

## New dependencies
No new dependencies. Sessions are built into Flask, and `check_password_hash` comes from
werkzeug, which is already installed.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug; compare them with `check_password_hash`, never `==`
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- Keep all SQL in `database/db.py`, and close every connection
- Use `url_for()` for every internal link, form action and redirect
- Read `secret_key` from the `SECRET_KEY` environment variable. If it is unset, generate a
  random one with `secrets.token_hex()`; never commit a key. With the random fallback,
  restarting the server (including a debug reload) signs everyone out
- Set `SESSION_COOKIE_SAMESITE` to `"Lax"` and leave `SESSION_COOKIE_HTTPONLY` on
- Trim and lowercase the email before lookup; never trim the password
- Do not apply the 8-character minimum at login: the demo password `demo123` has 7
- Use the same message and status for an unknown email and a wrong password. Also run a
  hash check against a dummy hash when the email is unknown, so response time does not
  reveal which emails are registered
- Call `session.clear()` before setting `user_id` at login, and on logout
- Store only `user_id` in the session: the cookie is signed, not encrypted
- If `user_id` refers to a user that no longer exists, treat the visitor as signed out
  instead of failing
- Never log, display or return the password or its hash
- On screens under 600px, `style.css` hides navbar links without the `nav-cta` class, so
  "Sign out" must use that class to stay reachable
- Send `Cache-Control: no-store` on `/login` and `/register`, so the Back button does not
  show a saved form to a signed-in user
- Do not implement `/profile` or any expense stub, and do not restrict access to them:
  each belongs to its own step
- Do not add "remember me", password reset or rate limiting

## Definition of done
- [ ] Signing in at `http://localhost:5001/login` as `demo@spendly.com` / `demo123`
      redirects to `/`, and the navbar shows "Demo User" and "Sign out"
- [ ] A newly registered user can sign in with the details they registered
- [ ] Signing in works when the email has different letter case or surrounding spaces
- [ ] A wrong password and an unknown email both show "Invalid email or password." with
      status 401, and the visitor stays signed out
- [ ] A blank email or password sent without browser validation shows an error with
      status 400
- [ ] After an error, the email stays filled in and the password is empty
- [ ] The signed-in state survives a page refresh and shows on `/terms` and `/privacy`
- [ ] Opening `/login` or `/register` while signed in redirects to `/`, including with the
      browser's Back button
- [ ] The landing page shows no sign-in or registration links while signed in
- [ ] "Sign out" redirects to `/`, and the navbar shows "Sign in" and "Get started" again
- [ ] Opening `/logout` while signed out redirects to `/` without an error
- [ ] "Sign out" is visible and works at a 375px wide viewport
- [ ] A session whose user has been deleted is treated as signed out, with no 500
- [ ] The "Account created. Please sign in." message still appears after registration
- [ ] `/profile` and the expense stubs behave as before
- [ ] `pytest` passes, including the registration tests, and does not modify
      `expense_tracker.db`
