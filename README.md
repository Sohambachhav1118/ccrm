# CCRM: College Corporate Relationship Management

One place for an organisation to run its college partnerships: colleges, contacts, MoUs, student engagements,
events, workshops, enquiries and follow-ups. Built for the Object Automation Open Challenge.

![Sign-in: three campuses at dusk. Two are lit because someone is in touch; the quiet one is dark](docs/sign-in.jpg)

![Today: partner colleges on a year planner, weakest first, each with a next step](docs/today.jpg)

## Run it

You need Python 3.12 or newer (if yours has another name, such as `python3`, use that). From this folder:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver
```

On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`. Open http://localhost:8000 and sign in.
Every demo account uses the password `ccrm-demo-2026`. In debug mode the sign-in page has
links that fill in a demo username for you.

| Username | Role | Can do |
|---|---|---|
| `manager` | Manager | Add and edit everything, read the activity log |
| `coordinator`, `coordinator2` | Coordinator | Add and edit contacts, engagements, events, workshops, enquiries and follow-ups; view colleges and MoUs |
| `viewer` | Viewer | Look, search and filter only |
| `admin` | Administrator | All of the above, plus staff accounts and deletions at `/admin/` |

All demo colleges, people and agreements are invented. `seed_demo --reset` deletes all records and starts again. It
refuses to run outside debug mode, because the demo password is published here.

Run the tests with `.venv/bin/python manage.py test --buffer`.

## Five-minute tour

1. Sign in as `coordinator`. **Today** puts partner colleges on a year planner, weakest first. Long gaps are the ones
   that have gone quiet. Each row has the reason and one suggested step.
2. Open the lowest-scoring college. Its own planner shows each kind of record on one line. The **Relationship pulse** shows five factors, the points for each, and what would
   win the missing ones back.
3. Follow a "Finish …" link, write what came of it and mark it done. The app tells you how far the pulse moved.
4. Follow a "Renew MOU-…" link. The follow-up form opens already filled in. Save it, and the college page now
   says "Already planned" instead of nagging.
5. Try to add a workshop that ends before it starts.
6. Sign in as `manager` and open **Activity log** to see who did all of that, with old and new values.

## What the judges asked for

### Reliability

| In the product | Where |
|---|---|
| Every form explains what is wrong and keeps what you typed. Date order, student counts, signing dates and unique codes are also database constraints, so a script cannot break those either | `crm/models.py` |
| Every create, change and delete is logged with the person and the old and new values, whether it came from the app or the admin. Only the bulk demo loader skips this | `crm/audit.py` |
| If two people edit the same record, the second is told; nobody's work is silently overwritten | `crm/forms.py` |
| Each request is one database transaction, so a failure part way saves nothing | `ATOMIC_REQUESTS` |
| A college that has records cannot be deleted | `PROTECT` foreign keys |
| Roles are checked on the server for every page and every save | `crm/views.py`, `crm/roles.py` |
| 64 automated tests, passing on both SQLite and PostgreSQL 16 | `crm/tests/` |

### Scalability

- **Indexes match the questions asked.** Each default sort and each dashboard list has its own composite index.
- **Lists stay flat.** 25 rows a page. A test proves that the number of queries does not grow with the number of rows.
- **No giant dropdowns.** You choose a college by searching, so forms work the same with 24 colleges or 5,000.
- **Scores are stored, not recalculated.** A change rescores one college. Lists sort on an indexed column.
- **Stateless web processes.** Sessions and data live in the database, so you add capacity by adding processes.

Measured with 5,000 colleges and about 56,000 linked records, using PostgreSQL 16 and three gunicorn workers on one
Apple-silicon laptop. These are local figures with no network delay, not a promise about any particular host:

| Page | Median | 95th percentile |
|---|---|---|
| Today, with the planner | 24 ms | 25 ms |
| Colleges list | 7 ms | 26 ms |
| College search, two words | 11 ms | 12 ms |
| Contacts, page 400 | 27 ms | 28 ms |
| One college with all its records | 17 ms | 20 ms |
| 300 requests, 30 at a time | 152 requests a second, no failures | 206 ms |

Try it yourself with `manage.py seed_demo --reset --colleges 5000`.

### Creativity: the year planner and Relationship Pulse

Most relationship systems store what happened and leave people to notice what did not. Partnerships rarely end in an
argument; they go quiet. A list cannot show you silence. A planner can, because nothing is drawn there. **Today** places
every call, visit, workshop and MoU on one twelve-month line per college and marks any silence of 90 days or more.

Behind it, every partner college gets a score out of 100 that **explains itself and proposes the next
move**.

| Factor | Points | Full marks when |
|---|---|---|
| Recent contact | 30 | A follow-up or event was completed in the last 30 days |
| Agreement | 25 | A signed MoU has more than 90 days left |
| Student outcomes | 20 | Students were hired or certified in the last 12 months |
| Promises kept | 15 | No follow-up is overdue |
| Responsiveness | 10 | No enquiry has waited over a week |

Why this feature: it only works because all eight areas are linked, so it shows what centralising buys you. It uses plain
rules instead of a trained model, so a manager can check every point, and there is no outside service to pay for or
send college data to. The weights are a starting point chosen by us, not derived from data. They live together in
`crm/pulse.py`.

![A college page: the score, its reasons and the steps that would raise it](docs/college.jpg)

## How it is built

```
Browser ── HTML forms and links, one stylesheet, no JavaScript build
   │
Django 5.2 LTS
   ├─ crm/areas.py    one description per area: columns, search, filters, form fields, saved views
   ├─ crm/views.py    one list, one detail and one form screen that read those descriptions, plus the dashboard
   ├─ crm/models.py   tables, rules, constraints and indexes
   ├─ crm/pulse.py    the score, its reasons and the suggested step
   ├─ crm/planner.py  where each record sits on the twelve-month planner
   ├─ crm/audit.py    on every save or delete: write the log entry, then rescore that college
   └─ crm/roles.py    what each role may do
   │
SQLite on a laptop, PostgreSQL in production (set DATABASE_URL)
```

**Why Django with server-rendered pages.** The job is forms, lists, permissions and linked records. Django supplies
sign-in, roles, validation, migrations and tests, so nearly all the code here is about colleges. A Python API with a
separate JavaScript front end would mean two codebases and two sets of validation for the same screens.

**Adding an area** takes a model, a migration, one entry in `areas.py` and a line in `roles.py`. It then has list,
search, filter, view and edit screens.

```
College ─┬─ Contact
         ├─ MoU
         ├─ Event (events and workshops share a table)
         ├─ StudentEngagement ──── may come from an Event
         ├─ Enquiry ────────────── may name a Contact
         └─ FollowUp ───────────── may concern a Contact, an Enquiry or an MoU
User ── owns Colleges, is assigned Enquiries and FollowUps
AuditLog ── every change to any of the above
```

Linked records must belong to the same college. The forms offer only valid choices and the models check again.

## Putting it into production

1. Create a PostgreSQL database with UTF-8 encoding.
2. Set the environment:

   | Variable | Example |
   |---|---|
   | `DATABASE_URL` | `postgres://user:password@host:5432/ccrm?sslmode=require` |
   | `CCRM_SECRET_KEY` | a long random string, kept secret |
   | `CCRM_ALLOWED_HOSTS` | `ccrm.example.org` |
   | `CCRM_TRUSTED_ORIGINS` | `https://ccrm.example.org` |
   | `CCRM_BEHIND_PROXY` | `1` if a load balancer handles HTTPS and always sets `X-Forwarded-Proto` |
   | `CCRM_TIME_ZONE` | `Asia/Kolkata` (the default) |

3. Build the image with `docker build -t ccrm .`, or install `requirements.txt` and run `manage.py collectstatic`.
4. On each release run `python manage.py migrate`, then start the web process (`gunicorn config.wsgi`).
5. Create the first administrator with `python manage.py createsuperuser`.
6. Schedule `python manage.py refresh_pulse` just after midnight, because scores also change as days pass. It took
   11 seconds for 5,000 colleges. If a run is missed, opening a college still refreshes that college.
7. Point the health check at `/healthz`. It answers only when the database does.

Debug mode is off unless you turn it on, and the app refuses to start without a secret key. HTTPS redirect, secure
cookies and HSTS are then on.

**When it outgrows this:** add PostgreSQL trigram indexes for search past a few hundred thousand records, put PgBouncer
in front of the database as web processes multiply, and move the nightly job to a queue.

## Submission notes

The challenge statement left these open, so we assumed:

- **Delivery:** this folder as a repository, with this README and a local demo.
- **Hosting:** no live deployment is expected. The steps to make one are above.
- **Deadline:** not stated.

## Design

The interface borrows from the year planner on an office wall. Surfaces are neutral, and ink blue marks only the main
action, where you are, and time itself: the today line and the MoUs that run along it. The typeface is
[Instrument Sans](https://github.com/Instrument/instrument-sans) (SIL Open Font Licence) and the icons are
[Lucide](https://lucide.dev) (ISC). Both are bundled with their licences, so the app works without an internet connection.

The sign-in scene is drawn in code, not a stock or generated picture. Its lit windows mean the same thing as the planner
below it: someone has been in touch. The page is public, so it uses invented examples and reads nothing from the database.

## Known limits

- The Dockerfile has not been built, because Docker was not available on the development machine. The same production
  settings were run with gunicorn and PostgreSQL directly.
- Sign-in attempts are not rate limited. Do that at the proxy, or add `django-axes`, before opening it to the internet.
- The app does not send email or reminders. Today is the reminder.
- Signed MoUs are linked by web address, not uploaded.
- Every signed-in role can view every college. There is no per-region or per-team separation.
- Wide tables scroll sideways on a phone.
- The administration screens at `/admin/` keep Django's standard look.
