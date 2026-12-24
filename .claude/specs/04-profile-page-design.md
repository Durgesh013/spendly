Spec: Profile Page
Overview
Replace the /profile stub with a fully designed profile page using static, hardcoded data.

The page should include a user information card, summary statistics, a transaction history table, and a category breakdown.

Build the complete UI in this step. Real database queries will be connected in Step 5. This allows the team to validate the design independently and prepare the template for backend integration.
Dependencies
- Step 1 – Database Setup
  The database schema must exist.
- Step 2 – Registration
  Users must be able to create accounts.
- Step 3 – Login and Logout
  User sessions must be established, and /profile must be a protected route.
Routes
Method	Route	Description
GET	/profile	Render the profile page for authenticated users. Redirect unauthenticated users to /login.
Database Changes
No database changes are required.

The existing users and expenses tables are sufficient. This step uses hardcoded data only.
Templates
Create templates/profile.html, extending base.html.

The page should contain four sections.
1. User Information Card
Display the following hardcoded information.
- Avatar with user initials
- Full name
- Email address
- Member-since date
2. Summary Statistics
Display three hardcoded statistics.
- Total amount spent
- Number of transactions
- Top spending category
3. Transaction History
Display a table containing recent expenses.

Each row should include
- Date
- Description
- Category badge
- Amount
Include at least three hardcoded transaction rows.
4. Category Breakdown
Display spending totals grouped by category.

Use either a simple list or progress-bar rows.

Include at least three categories.
Files to Change
app.py
Replace the /profile stub with a view function that
- Redirects unauthenticated users to /login.
- Passes hardcoded context variables to profile.html.
- Does not perform database queries.
Files to Create
- templates/profile.html
New Dependencies
No new dependencies are required.
Implementation Rules
- Do not use SQLAlchemy or other ORMs.
- Use raw sqlite3 through get_db() if database access is needed in future steps.
- Always use parameterized SQL queries. Never use string formatting to construct SQL queries.
- Continue using Werkzeug for password hashing. Leave existing authentication unchanged.
- Use CSS variables for colors. Avoid hardcoded hexadecimal color values.
- All templates must extend base.html.
- Do not use inline styles.
- Check authentication using session.get("user_id").
- Redirect unauthenticated users using redirect(url_for("login")).
- Pass all profile data as hardcoded Python dictionaries and lists from app.py.
- Do not execute database queries in this step.
- Use CSS classes for category badges and progress indicators.
Definition of Done
- [ ] Visiting /profile without authentication redirects to /login.
- [ ] Visiting /profile while authenticated returns HTTP 200.
- [ ] The page displays a user information card with a name and email.
- [ ] The page displays at least three summary statistics.
- [ ] The transaction history table contains at least three hardcoded rows.
- [ ] The category breakdown displays at least three categories.
- [ ] The navbar displays the logged-in username and a logout link.
- [ ] profile.html contains no hexadecimal color values.
- [ ] All colors are defined through CSS variables.
- [ ] No inline styles or database queries are introduced.