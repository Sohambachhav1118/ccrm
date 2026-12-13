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
| `coordinator`, `coordinator2` | Coordinator | Add and edit contacts, engagements, events (including which colleges take part), workshops, enquiries and follow-ups; view colleges and MoUs |
| `viewer` | Viewer | Look, search, filter and download only |
| `admin` | Administrator | All of the above, plus staff accounts and deletions at `/admin/` |

Every role can open **Reports**, download lists as CSV and open signed MoUs. The API gives each role the same rights.

All demo colleges, people and agreements are invented. `seed_demo --reset` deletes all records and starts again. It
refuses to run outside debug mode, because the demo password is published here.

Run the tests with `.venv/bin/python manage.py test --buffer`.

Python is all you need. The screens are written in React, and the built file, `crm/static/crm/app.js`, comes with the
project.

### Changing the front end

The source is in `frontend/`. You need Node 22.22.2 or later in the 22 series, 24.15 or later in the 24 series, or
26 and later. Node 20.19 can build the app but not run its tests.

```bash
cd frontend && npm install
npm run dev      # rebuilds each time you save; reload the page to see it
npm run build    # builds once
npm test
```

Keep Django running as above while you work. Both build commands write `crm/static/crm/app.js`.

## Five-minute tour

1. Sign in as `coordinator`. **Today** puts partner colleges on a year planner, weakest first. Long gaps are the ones
   that have gone quiet. Each row has the reason and one suggested step.
2. Open the lowest-scoring college. Its own planner shows each kind of record on one line. The **Relationship
   pulse** shows five factors, the points for each, and what would win the missing ones back.
3. Follow a "Finish …" link, write what came of it and mark it done. The app tells you how far the pulse moved.
4. Follow a "Renew MOU-…" link. The follow-up form opens already filled in. Save it, and the college page now
   says "Already planned" instead of nagging.
5. Try to add a workshop that ends before it starts.
6. Open a completed event, choose **Add a college** and pick another partner. The event now appears on that college's
   planner too, and counts as contact with it.
7. Sign in as `manager` and open **Activity log** to see who did all of that, with old and new values.
8. Edit an MoU and add a PDF as its signed copy. Then open **Reports**, change the dates and download the CSV.

## What the judges asked for

### Reliability

| In the product | Where |
|---|---|
| Every form explains what is wrong and keeps what you typed. Date order, student counts, signing dates and unique codes are also database constraints, so a script cannot break those either | `crm/models.py` |
| Every create, change and delete is logged with the person and the old and new values, whether it came from the app or the admin. Only the bulk demo loader skips this | `crm/audit.py` |
| If two people edit the same record, the second is told; nobody's work is silently overwritten. `/admin/` does not check this | `crm/forms.py` |
| Each request is one database transaction, so a failure part way saves nothing | `ATOMIC_REQUESTS` |
| A college that has records cannot be deleted | `PROTECT` foreign keys |
| Roles are checked on the server each time a screen asks for data and on every save | `crm/screens.py`, `crm/roles.py` |
| In the app and the API, a signed copy must be PDF, .docx, PNG or JPEG, up to 10 MB, and its first bytes must match that type. It can only be opened through an address that checks the role | `crm/forms.py`, `crm/screens.py` |
| The API saves through the same forms as the screens, so the same rules hold. A change based on an old copy is refused | `crm/api.py` |
| Text that a spreadsheet would run as a formula is made safe in every CSV download | `crm/reports.py` |
| The browser is told to run only this app's own scripts, so text typed into a record can never run as code | `config/csp.py` |
| 113 automated tests of the server, passing on both SQLite and PostgreSQL 16 | `crm/tests/` |
| 14 automated tests of the React screens | `frontend/` |

### Scalability

- **Indexes match the questions asked.** Each default sort and each dashboard list has its own composite index.
- **Lists stay flat.** 25 rows a page. A test proves that the number of queries does not grow with the number of rows.
- **Downloads are streamed.** A full list is read 500 rows at a time, and a test proves that the number of queries does not grow.
  The API sends 25 records a page, 100 at most.
- **No giant dropdowns.** You choose a college by searching, so forms work the same with 24 colleges or 5,000.
- **Scores are stored, not recalculated.** A change rescores only the colleges it touches. Lists sort on an
  indexed column.
- **Web processes hold no records.** Sessions and data live in the database, so you add capacity by adding processes.
  Signed copies are files, so processes on different machines need one shared folder.

Measured with 5,000 colleges and about 62,000 linked records, using PostgreSQL 16 and three gunicorn workers of four threads on one
Apple-silicon laptop. These are local figures with no network delay, not a promise about any particular host:

| Page | Median | 95th percentile |
|---|---|---|
| Today, with the planner | 23 ms | 24 ms |
| Colleges list | 5 ms | 6 ms |
| College search, two words | 9 ms | 9 ms |
| Contacts, page 400 | 13 ms | 14 ms |
| One college with all its records | 26 ms | 30 ms |
| Reports | 17 ms | 18 ms |
| API, first page of colleges | 5 ms | 6 ms |
| 300 requests, 30 at a time | 205 requests a second, no failures | 264 ms |

Try it yourself with `manage.py seed_demo --reset --colleges 5000`.

### Creativity: the year planner and Relationship Pulse

Most relationship systems store what happened and leave people to notice what did not. Partnerships rarely end in an
argument; they go quiet. A list cannot show you silence. A planner can, because nothing is drawn there. **Today** places
every call, visit, workshop and MoU on one twelve-month line per college and marks any silence of 90 days or more.

Behind it, every partner college gets a score out of 100 that **explains itself and proposes the next
move**.

| Factor | Points | Full marks when |
|---|---|---|
| Recent contact | 30 | A follow-up, or an event the college hosted or joined, was completed in the last 30 days |
| Agreement | 25 | A signed MoU has more than 90 days left |
| Student outcomes | 20 | Students were hired or certified in the last 12 months |
| Promises kept | 15 | No follow-up is overdue |
| Responsiveness | 10 | No enquiry has waited over a week |

Why this feature: it only works because all eight areas are linked, so it shows what centralising buys you. It uses plain
rules instead of a trained model, so a manager can check every point, and there is no outside service to pay for or
send college data to. The weights are a starting point chosen by us, not derived from data. They live together in
`crm/pulse.py`.

![A college page: the score, its reasons and the steps that would raise it](docs/college.jpg)

## Signed copies, shared events and reports

- **Signed copies.** An MoU can hold one file: PDF, Word (.docx), PNG or JPEG, up to 10 MB. The first bytes must match the
  type in the file name. Files are stored under random names with no public address, and anyone who may view the MoU can
  download it. A link to a copy kept elsewhere still works.
- **Shared events.** An event or workshop has one host and any number of other colleges taking part, each with its own
  registered and attended counts. It appears on every one of their planners and, once completed, counts as contact in
  their scores. A guest's own page names the host and shows the guest's counts. A college cannot be removed from an
  event while it has a student programme that came from it.
- **Reports.** One page shows partnerships by stage, MoUs, student programmes, events and work per person. Programmes,
  events and finished follow-ups cover the dates you choose, the last 365 days at first; the rest is as of today.
- **CSV downloads.** The report and each area's list have a download button. A list download has every field of every
  record that matches the search and filters, not only the page on screen.

## REST API

The API covers the same eight areas as the screens, with the same forms, search, filters and roles. This example works
with the demo data while the app is running:

```bash
# Get a token
TOKEN=$(curl -s http://localhost:8000/api/token/ -d username=manager -d password=ccrm-demo-2026 | cut -d'"' -f4)

# Find a college
curl -s "http://localhost:8000/api/colleges/?q=kaveri" -H "Authorization: Token $TOKEN"

# Add a contact. COLLEGE is the "id" in the last answer: 1 on a fresh copy, higher after a --reset
COLLEGE=1
curl -s http://localhost:8000/api/contacts/ -H "Authorization: Token $TOKEN" \
  -d college=$COLLEGE -d "name=Dr Meena Iyer" -d designation=Dean -d email=meena.iyer@example.com
```

| Request | Does |
|---|---|
| `POST /api/token/` | Swaps a username and password for a token. Limited to 10 tries a minute from one address, counted together with the sign-in page |
| `GET /api/` | Lists the areas your role can view |
| `GET /api/<area>/` | Lists records. Takes `q`, `college`, `view`, the area's filters, `page` and `size` |
| `POST /api/<area>/` | Adds a record. Everything except a college needs a `college` id |
| `GET /api/<area>/<id>/` | Reads one record |
| `PATCH /api/<area>/<id>/` | Changes the fields you send. Must include the `updated_at` you last read |
| `GET /api/mous/<id>/signed-copy/` | Downloads the signed copy |

Send JSON or form data; a signed copy goes as a multipart `document` field. A `PATCH` with an old `updated_at` is
answered 409, so read the record again and retry. Lists include closed and finished records unless you pass a `view`,
such as `view=open`. There is no delete. The addresses under `/api/screens/` and `/api/session/` belong to the app's own
pages. They use the browser's sign-in, not a token.

**Why token login and not JWT.** Each request looks the token up, so deleting it at `/admin/` or deactivating the account
ends access at once, while a JWT normally works until it expires.

## How it is built

```
Browser ── React screens, one stylesheet; JSON from /api/screens/, with the sign-in in a cookie
Scripts ── JSON over the REST API, with a token
   │
Django 5.2 LTS, with Django REST framework for the API
   ├─ crm/areas.py    one description per area: columns, search, filters, form fields, saved views
   ├─ crm/listing.py  search, filters and saved views, shared by the screens, the downloads and the API
   ├─ crm/forms.py    one form for every area, with the checks on uploads and on two people editing at once
   ├─ crm/screens.py  what each screen shows and does, as JSON: one list, one detail and one form for every area,
   │                  plus Today, reports, the activity log and sign-in
   ├─ crm/show.py     how a date, a status, a link or a form field reads on screen
   ├─ crm/urls.py     the address of each page and of its data
   ├─ crm/api.py      the same areas as JSON for other systems, through the same forms and roles
   ├─ crm/reports.py  the figures on the reports page and the CSV downloads
   ├─ crm/models.py   tables, rules, constraints and indexes
   ├─ crm/pulse.py    the score, its reasons and the suggested step
   ├─ crm/planner.py  where each record sits on the twelve-month planner
   ├─ crm/audit.py    on every save or delete: write the log entry, then rescore the colleges it touches
   └─ crm/roles.py    what each role may do
   │
SQLite on a laptop, PostgreSQL in production (set DATABASE_URL)
Signed copies in a folder on disk (set CCRM_MEDIA_ROOT)

frontend/src/         the React source, built into crm/static/crm/app.js
   ├─ app.jsx         reads the address, asks Django for that screen and picks the component that draws it
   ├─ api.js          the one place that talks to Django
   ├─ parts.jsx       pieces that several screens share, such as tables, badges and the planner
   ├─ Shell.jsx       the menu and everything around a screen
   ├─ SignIn.jsx      the sign-in page
   └─ screens/        one component for each kind of screen
```

**Why React with Django.** React draws the screens. Changing a filter or opening a record updates the page without
reloading it. Django holds every rule: forms, roles, scores, dates and wording. A rule is written once, and React shows
what Django decided. Each page has one address, such as `/colleges/5/`, and its data sits at the same address under
`/api/screens/`. The sign-in is a cookie that scripts on the page cannot read, so no token sits in the browser. The cost is
a second language and a build step for anyone who changes the screens.

**Adding an area** takes a model whose `area` is the new address, its name in `TRACKED` in `models.py` (for the activity
log and `/admin/`), a migration, one entry in `areas.py` and its name in `roles.py`. It then has list, search, filter, view
and edit screens, a place in the menu, a CSV download and API addresses. The React code does not change, because the
shared screens draw whatever Django describes. Use an icon that is already in `crm/static/crm/icons.svg`, or add one
there. Roles already in a database are left alone, so grant them the new permissions at `/admin/`.

```
College ─┬─ Contact
         ├─ MoU
         ├─ Event (events and workshops share a table; this college is the host)
         │    └─ EventGuest ───── another College taking part, with its own counts
         ├─ StudentEngagement ──── may come from an Event
         ├─ Enquiry ────────────── may name a Contact
         └─ FollowUp ───────────── may concern a Contact, an Enquiry or an MoU
User ── owns Colleges, is assigned Enquiries and FollowUps
AuditLog ── every change to any of the above except User
```

Linked records must belong to the same college, except that a student engagement may come from an event its college
joined as a guest. The forms offer only valid choices and the models check again.

## Putting it into production

1. Create a PostgreSQL database with UTF-8 encoding.
2. Set the environment:

   | Variable | Example |
   |---|---|
   | `DATABASE_URL` | `postgres://user:password@host:5432/ccrm?sslmode=require` |
   | `CCRM_SECRET_KEY` | a long random string, kept secret |
   | `CCRM_ALLOWED_HOSTS` | `ccrm.example.org` |
   | `CCRM_TRUSTED_ORIGINS` | `https://ccrm.example.org` |
   | `CCRM_BEHIND_PROXY` | `1` if one load balancer handles HTTPS and always sets `X-Forwarded-Proto` and `X-Forwarded-For` |
   | `CCRM_MEDIA_ROOT` | `/srv/ccrm/media`, a folder for signed copies that the app can write to (default: `media/` here) |
   | `CCRM_TIME_ZONE` | `Asia/Kolkata` (the default) |

3. Build the image with `docker build -t ccrm .`, or install `requirements.txt` and run `manage.py collectstatic`.
   Keep signed copies on a persistent disk or volume, or they are lost when the server is replaced. In the image, leave
   `CCRM_MEDIA_ROOT` unset and mount a volume at `/app/media`. Back the files up along with the database.
4. On each release run `python manage.py migrate`, then start the web process with
   `gunicorn config.wsgi --workers 3 --threads 4`. Without threads, a few slow downloads can hold up everyone else.
5. Create the first administrator with `python manage.py createsuperuser`.
6. Schedule `python manage.py refresh_pulse` just after midnight, because scores also change as days pass. It took
   12 seconds for 5,000 colleges. If a run is missed, opening a college still refreshes that college.
7. Point the health check at `/healthz`. It answers only when the database does.

Debug mode is off unless you turn it on, except that `manage.py` turns it on when `DATABASE_URL` is not set. Outside
debug mode the app refuses to start without a secret key, and HTTPS redirect, secure cookies and HSTS are on.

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

The sign-in scene is an SVG drawn in code. Its lit windows mean the same thing as the planner
below it: someone has been in touch. The page is public, so it uses invented examples and reads nothing from the database.

## Known limits

- The Dockerfile has not been built, because Docker was not available on the development machine. The same production
  settings were run with gunicorn and PostgreSQL directly.
- The sign-in page and `/api/token/` share one limit of 10 tries a minute from each address. Correct passwords count too, so
  a busy office behind one address can reach it. Each web process keeps its own count, so three workers can allow up to 30.
  The separate sign-in page at `/admin/` has no limit. Limit all three at the proxy, or add `django-axes`, before opening
  the app to the internet.
- The app needs JavaScript. Without it, a page only says so.
- The app does not send email or reminders. Today is the reminder.
- Signed copies that are replaced or removed stay on disk. Uploads are not scanned for viruses.
- API tokens do not expire on their own, though changing a password ends that person's token. CSV downloads need a browser sign-in, not a token.
- Which colleges take part in an event can be seen and changed on the screens, not through the API.
- Every signed-in role can view every college. There is no per-region or per-team separation.
- Wide tables scroll sideways on a phone.
- The administration screens at `/admin/` keep Django's standard look. They do not
  warn when two people edit the same record, and signed copies can only be added in the app or the API.
