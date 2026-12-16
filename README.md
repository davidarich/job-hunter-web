# Job Hunter

Job application tracker written in Python using the Django framework. Built using Claude Code.

## Features

### Jobs and applications

- **Dashboard** with an area chart of your jobs by status over the past two
  weeks.
- **Best skill matches** on the dashboard: the jobs you haven't applied to,
  ranked by how many of their skills are on your resume. **Criteria** (the
  button on the card) limits them with groups of rules: a job must satisfy
  every rule in at least one group, so "(location contains Pittsburgh and
  hybrid) or (location is any of USA, United States and remote)" is two
  groups. Rules can use almost any job field (title, company, location,
  workplace type, skills, salary, dates and more) with operators such as
  contains, equals, starts/ends with, is any of, between, is blank, and their
  negations. The fields and operators are defined in
  `tracker/match_criteria.py`.
- **Advanced Search** on every list (jobs, companies, skills, and the
  navigation links and categories): the link next to a list's search replaces
  its search and filters with the same criteria builder, with each list's own
  fields (for jobs, also status and last updated). The criteria aren't saved:
  they're in the page's address, so paging, sorting and bookmarks keep them.
  **Basic Search** returns to the usual search.
- **Jobs page** with three views of the same jobs:
  - **Table:** search, filters, sorting and paging.
  - **List:** large cards with each job's details, skills and a collapsible
    description.
  - **Kanban:** a board with a column per open status. Change a job's status
    from the card's menu or by dragging the card by its handle, with Undo for
    each move.
- **Job pages** with the job's details, skills, description and full status
  history. Jobs track location, workplace type (in office, hybrid or remote),
  salary range, posting link and skills.
- **Hiring system detection:** a job's page shows which applicant tracking
  system its posting link belongs to, such as Greenhouse, Lever, Workday or
  Ashby.
- **Clean posting links:** links are saved without tracking parameters
  (`utm_source`, `gclid`, `ref` and the like). Anything that resembles an ID,
  such as `gh_jid` or `jobId`, is kept, and so are other parameters a hiring
  system may need. The rules are in `tracker/posting_urls.py`.
- **Statuses:** Applied, Responded, Interviewing, Offer, Closed and Ignored
  (for jobs you've decided not to pursue). The history of every status change
  is recorded.

### Companies and contacts

- **Shared companies list** with search and paging, managed by staff from the
  app's Admin section (like skills), and a page for each company with its
  details, mission statement, and your own contacts and jobs there.
- **CSV import** for staff, with a step to match the file's columns to the
  company fields.
- **Contacts** at each company, private to the user who added them, with
  email, phone and LinkedIn profile.

### Resume

- **Resume page** with a summary, work history, skills, education and
  certifications.
- **Career breaks:** work history entries without an employer, such as a
  sabbatical or medical leave.
- **In-progress education and certifications** with an expected completion
  date.
- **Fill in from resume:** upload a PDF and the summary, positions, skills,
  education and certifications are picked out with rules (no AI), including
  two-column layouts. Everything is shown on a review page to correct before
  anything is added. The uploaded PDF is kept with your resume, so you can
  download it later.
- **Context page:** titled notes for AI to consider when it fills in
  applications and writes answers for you, such as work authorization, salary
  expectations or what to stress. The API's `GET /application-context` gives
  them out with your profile and resume in one response.

### Data and accounts

- **Private data:** each user sees only their own records.
- **Soft delete with Undo** for companies, jobs, resume entries and skills,
  plus **Recently deleted** pages to restore them later (shared companies and
  skills are restored by staff).
- **Navigation links:** staff add links to the side panel from the app's Admin
  section, grouped under categories they can order and disable. A link or a whole category
  can be limited to staff. External links
  open in a new tab; internal ones are shown in a frame inside the app (sites
  that refuse framing show a blank page). They aren't in the API or MCP server.
- **Shared skills list** managed by staff from the app's Admin section.
- **Accounts:** log in with your email address. Your profile includes a
  preferred name, phone number and profile photo.
- **Mock data:** a `seed` command creates realistic, fictional data for
  development.
- **SQLite or PostgreSQL:** SQLite by default, with no setup; PostgreSQL by
  setting one environment variable, in development or production.

### API

- **JSON REST API** to add, read and update jobs, companies, skills and your
  Context notes, with interactive docs. A job can name an existing company,
  and set its status, which is added to the status history.
- **OAuth 2.0 authentication** (the refresh token grant): refresh tokens
  are created and revoked on the API tokens page and exchanged for
  short-lived access tokens. An app an administrator registers can instead
  connect from the browser, limited to the permissions the user allows.
- **Runs on its own:** the API can be served by a separate container, sharing
  the database with the web app.
- **Creation source:** companies, jobs and skills record whether they were
  added in the app (Manual), through the API or through the MCP server, shown
  on each one's page.

### MCP server

- **AI agents** AI Agents can list,
  read, add and change jobs, companies, skills and your Context notes, with the same rules as the
  API, through a [Model Context Protocol](https://modelcontextprotocol.io/)
  server.
- **Application documents:** once you've submitted an application, an MCP
  client can record it in one step: the resume and cover letter PDFs you sent
  are saved in your files and linked to the job's application, the cover
  letter's text is saved, and the job is marked applied. The job's page shows
  them under **Application documents**.
- **Log in from the app:** the agent opens a browser to a consent page (OAuth
  2.0 with PKCE); connected apps are listed, and can be disconnected, on the
  API tokens page.
- **Runs on its own** in a third container, sharing the database.

## Development

### Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py tailwind runserver
```

`createsuperuser` asks for your email address, name and phone number (with
its country code, e.g. `+1 555 123 4567`). Then open http://127.0.0.1:8000/ and
log in with that email address and password. You'll land on the dashboard. The
admin is at http://127.0.0.1:8000/admin/.

Users are an `accounts.User` model (see `accounts/models.py`): people log in
with their email address, which is matched ignoring case.

### Mock data

To fill the dashboard with realistic, entirely fictional data for development:

```powershell
python manage.py seed
```

This adds 60 jobs across 30 companies for a user, with contacts, applications,
cover letters and a status history spread over the past 30 days, so the chart
and job table have something to show. Running it again adds more jobs and
reuses the shared companies.

It also creates 40 shared skills (programming languages, frameworks, DevOps
tools and public cloud features) the first time it runs, and gives each seeded
job a mix of them. Skills belong to no user, so they're only created once and
`--clear` leaves them in place.

| Option         | Effect                                                                                                                                                                  |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--user EMAIL` | The user to add data for (optional when there's only one user)                                                                                                          |
| `--jobs N`     | Create N jobs (default 60)                                                                                                                                              |
| `--days N`     | Spread activity over the past N days (default 30)                                                                                                                       |
| `--seed N`     | Use a fixed random seed, for the same data every run                                                                                                                    |
| `--clear`      | Delete that user's contacts, jobs, applications and cover letters first; the shared companies and other users' data are kept (asks to confirm; add `--noinput` to skip) |
| `--force`      | Run even when `DEBUG` is off (refused by default, to protect production data)                                                                                           |

### Importing companies

Staff can use **Import companies** on the Companies page: upload a `.csv` file
(up to 1 MB and 2,000 rows) with a header row, choose which column fills each
field, and import. Only the name is required. Staffing agency cells are
`yes`/`true`/`1` or `no`/`false`/`0`/blank.

From the command line, companies and their careers pages can be added from a
CSV file with `Company Name` and `Career Page URL` columns:

```powershell
python manage.py import_companies companies.csv --dry-run  # report only
python manage.py import_companies companies.csv
```

Either way, names match ignoring case, so it's safe to run again. A company that
already exists only has its blank fields filled in, deleted companies stay
deleted, and rows that fail validation are listed and skipped.

### Importing skills

Staff can use **Import skills** on the Skills page, which works the same way,
with a name and an optional description. From the command line, use a CSV file
with `Skill Name` and `Description` columns:

```powershell
python manage.py import_skills skills.csv --dry-run  # report only
python manage.py import_skills skills.csv
```

A skill that already exists only has a blank description filled in, and deleted
skills stay deleted.

### Users and data

Each user has their own private data. Jobs, contacts and uploaded files belong
to a user (`user_owner`); applications, cover letters and status history belong
to whoever owns their job. Views get data only through `tracker/ownership.py`,
so the dashboard always shows just the logged-in user's records, superusers
included. In the admin, superusers see every user's records, with a **User
owner** column and filter.

Companies and skills are the exception: they're shared by everyone, have no
owner, and only staff add or change them. Everyone can read them and pick them
for their jobs; a company's job count is the viewer's own jobs there.

Uploaded files are private too: they're stored as
`uploads/files/<user id>/<random id>.<ext>` and served only to their owner (or a
superuser), as downloads, never as public media.

A file records when it was added (`created_at`) and, for documents recorded with
an application, its size in bytes (`size`). An application can link the resume
and cover letter it was sent with (`Application.resume_file` and
`cover_letter_file`, files of the job's owner); deleting such a file from your
files only unlinks it.

### Styling

The app is styled with [Tailwind CSS](https://tailwindcss.com/) through
[django-tailwind-cli](https://django-tailwind-cli.rtfd.io/), which runs
Tailwind's standalone CLI, so Node.js isn't needed. The CLI is downloaded to
`.django_tailwind_cli/` on first use.

- `tailwind/app.css` holds the theme (colours, fonts) and shared form styles.
- `python manage.py tailwind runserver` starts the dev server and recompiles
  the CSS whenever a template or `tailwind/app.css` changes.
- `python manage.py tailwind build` compiles the CSS once, to
  `assets/css/tailwind.css`. That file is generated, so it isn't committed. The
  Docker build compiles it.

`requirements-dev.txt` installs the app's dependencies from `requirements.txt`
plus the development tools: [Ruff](https://docs.astral.sh/ruff/) for linting,
[basedpyright](https://docs.basedpyright.com/) for type checking and
[django-types](https://github.com/sbdchd/django-types) for Django type
information. To install only what the app needs to run, use
`pip install -r requirements.txt` instead.

### Checks

```powershell
ruff check .
ruff format --check .
basedpyright
python manage.py test                 # on SQLite, or the database you've chosen
./scripts/test-postgres.ps1           # on PostgreSQL, in a throwaway Docker container (Windows)
./scripts/test-postgres.sh            # the same, on Linux and macOS
```

GitHub Actions (`.github/workflows/tests.yml`) runs Ruff and basedpyright, and
the tests on SQLite and PostgreSQL with Python 3.13 (the Docker image's) and
3.15, on every push and pull request.

`pyrightconfig.json` points basedpyright at `.venv`, so editors that use
basedpyright or Pyright (such as Zed) find the same packages as the command line.

## API

The JSON API is at `/api/v1/`, built with
[Django Ninja](https://django-ninja.dev/) in the `api` app. Interactive docs
(which can send requests too) are at http://127.0.0.1:8000/api/v1/docs, and the
OpenAPI schema at `/api/v1/openapi.json`. In the docs, **Authorize** takes an
access token (see below), not a refresh token.

### Authentication (OAuth 2.0)

The API uses OAuth 2.0 with the refresh token grant
([RFC 6749](https://www.rfc-editor.org/rfc/rfc6749#section-6)) and bearer
access tokens ([RFC 6750](https://www.rfc-editor.org/rfc/rfc6750)):

1. On the **API tokens** page (under **Account** in the sidebar), give the
   token a name (what will use it) and select **Create token**. You get a **refresh token**
   (`rt_...`), shown once.
2. The program exchanges the refresh token at the token endpoint. It gets an
   **access token** (`at_...`) that lasts 15 minutes, and a **new refresh
   token**:

   ```powershell
   $tokens = Invoke-RestMethod http://127.0.0.1:8000/api/v1/oauth/token -Method Post `
     -Body @{ grant_type = "refresh_token"; refresh_token = "rt_..." }
   # $tokens: access_token, token_type ("Bearer"), expires_in (900), refresh_token
   ```

3. Every other request sends the access token:

   ```powershell
   $headers = @{ Authorization = "Bearer $($tokens.access_token)" }
   Invoke-RestMethod http://127.0.0.1:8000/api/v1/jobs -Headers $headers
   ```

4. Shortly before the access token expires (`expires_in` seconds after the
   exchange), or when a request gets a 401, the program exchanges its latest
   refresh token again.

An access token can be used for any number of requests, in parallel, until it
expires, so rapid requests need only one exchange every 15 minutes.

**How the tokens behave**

- **Each refresh token works once:** the program must keep the new one from
  each exchange. Sending a used refresh token again means it may have been
  copied, so that token's access is revoked: every token it led to stops
  working, and you create a new one on the API tokens page. There's no grace
  period, so this includes two exchanges of the same refresh token at the same
  moment.
- **Exchange one at a time:** a program that makes requests in parallel should
  let only one exchange run, with the other requests waiting for its result:

  ```js
  let refreshing = null
  async function accessToken() {
    if (tokens.expiresAt - Date.now() > 60_000) return tokens.access // refresh a minute early
    refreshing ??= refresh().finally(() => {
      refreshing = null
    }) // one exchange at a time
    return (await refreshing).access
  }
  ```

- **Refresh tokens expire** 90 days after they're issued, if not exchanged by
  then. Each exchange gives a new one, so a program that exchanges at least
  every 90 days never needs a new token from the API tokens page.
- **Requests send only the access token.** A refresh token sent as the bearer
  token is refused, with a message saying to exchange it.
- **Tokens are opaque and stored only as hashes.** Revoking access on the
  API tokens page, or deactivating a user, takes effect immediately. Staff can
  also revoke access in the admin, under **API grants**.
- **The token endpoint:**
  - takes form-encoded parameters (`application/x-www-form-urlencoded`), as
    OAuth requires.
  - needs no client ID: clients are public, and the refresh token is the
    credential.
  - answers errors in OAuth's format: `{"error": "invalid_grant",
"error_description": "..."}`, with `invalid_request`, `invalid_grant` or
    `unsupported_grant_type`.
- **No cookies or CSRF:** the API never uses the site's login cookie, so it
  needs no CSRF token.
- **Kept out of logs and error reports:** tokens are never accepted in URLs,
  pages and responses that show a token aren't cached, and server error
  reports leave out tokens.
- **Serve it over HTTPS:** OAuth 2.0 requires TLS, since anyone who can read the
  traffic can use the tokens. The app and its containers serve plain HTTP, so
  put them behind an HTTPS reverse proxy before using them anywhere but your
  own machine.

### Apps that connect from the browser

An app that should connect without a copied token, such as a job importer,
is registered once by an administrator:

```
python manage.py register_api_client --name "Job importer" \
    --redirect-uri https://importer.example.com/connect/callback \
    --scope profile:read --scope jobs:read --scope jobs:create --scope jobs:sync
```

It prints the app's client ID. The app then uses the same authorization code
flow with PKCE as the MCP server's clients (below), sending the API's URL
(`<DJANGO_OAUTH_ISSUER>/api/v1`) as `resource` and the `scope` it wants. The
user sees those permissions on the consent page, and the app under **Connected
apps**.

| Scope                               | Endpoints                                                             |
| ----------------------------------- | --------------------------------------------------------------------- |
| `profile:read`                      | `GET /me`                                                             |
| `application-context:read`          | `GET /application-context`                                            |
| `context:read`, `context:write`     | Reading, and adding or changing, your context notes                   |
| `jobs:read`                         | `GET /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/application/documents` |
| `jobs:create`                       | `POST /jobs`                                                          |
| `jobs:update`                       | `PATCH /jobs/{id}`, `POST /jobs/{id}/application/record`              |
| `jobs:sync`                         | `POST /jobs/{id}/sync`                                                |
| `companies:read`, `companies:write` | Reading, and adding or changing, companies                            |
| `skills:read`, `skills:write`       | Reading, and adding or changing, skills                               |

Without a scope the answer is 403 `insufficient_scope`. Staff-only endpoints
still need a staff user. Tokens made on the API tokens page aren't limited by
scopes, and apps that register themselves can't use the API at all.

### Endpoints

| Method and path                               | What it does                                                                                                                                                                                                                                                                                                                                                                                                          |
| --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /api/v1/oauth/token`                    | Exchange a refresh token for an access token and a new refresh token (no access token needed)                                                                                                                                                                                                                                                                                                                         |
| `POST /api/v1/oauth/revoke`                   | End the access a token gives (RFC 7009; no access token needed)                                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/v1/me`                              | The user the access token belongs to                                                                                                                                                                                                                                                                                                                                                                                  |
| `GET /api/v1/application-context`             | Everything AI needs to fill in job applications for you, in one response: `profile` (names, email, phone number), `resume` (summary, skills, work history, education and certifications; dates are months, `YYYY-MM`) and `context` (your notes from the Context page, oldest first). With `application_id` (one of your jobs' IDs), `job` holds that job as `GET /jobs/{id}` gives it; otherwise it's `null`         |
| `GET /api/v1/context-notes`                   | Your notes from the Context page, oldest first (not paged: a plain list). `title` gives only the notes with exactly that title (trimmed, case-sensitive)                                                                                                                                                                                                                                                              |
| `POST /api/v1/context-notes`                  | Add a context note: `title` (at most 200 characters) and `text` (at most 20,000), with the Context page's rules                                                                                                                                                                                                                                                                                                       |
| `GET`, `PATCH /api/v1/context-notes/{id}`     | Read or change one of your context notes                                                                                                                                                                                                                                                                                                                                                                              |
| `GET /api/v1/companies`                       | The shared companies, by name. `q` searches names                                                                                                                                                                                                                                                                                                                                                                     |
| `POST /api/v1/companies`                      | Add a company (staff only)                                                                                                                                                                                                                                                                                                                                                                                            |
| `GET`, `PATCH /api/v1/companies/{id}`         | Read a company, or change it (staff only)                                                                                                                                                                                                                                                                                                                                                                             |
| `GET /api/v1/jobs`                            | Your jobs, most recently updated first. Filters: `q` (title or company), `status` (`all` by default, `open`, `none` for not applied, or a status), `company` (an ID) and `posting_url` (the same posting as this link, e.g. to check whether a posting is already saved: copies that differ only in tracking parameters, http or https, `www.`, letter case, a trailing slash, parameter order or an `#anchor` match) |
| `POST /api/v1/jobs`                           | Add a job                                                                                                                                                                                                                                                                                                                                                                                                             |
| `GET`, `PATCH /api/v1/jobs/{id}`              | Read or change a job, including its status                                                                                                                                                                                                                                                                                                                                                                            |
| `POST /api/v1/jobs/{id}/sync`                 | Update a job from the posting it was imported from                                                                                                                                                                                                                                                                                                                                                                    |
| `POST /api/v1/jobs/{id}/application/record`   | Record that you applied, after submitting the application: `resume` and `cover_letter` (each `name` and `content_base64`, a PDF of at most 5 MB; the cover letter also `text`) are saved in your files and linked to the job's application, and the job is marked applied. The same rules as the MCP server's `record_application` (see [MCP server](#mcp-server)): a closed job is a 422                             |
| `GET /api/v1/jobs/{id}/application/documents` | The documents and cover letter text recorded with the job's application; `include_content=true` adds each PDF as base64                                                                                                                                                                                                                                                                                               |
| `GET /api/v1/skills`                          | The shared skills, by name. `q` searches names and descriptions                                                                                                                                                                                                                                                                                                                                                       |
| `POST /api/v1/skills`                         | Add a skill (staff only)                                                                                                                                                                                                                                                                                                                                                                                              |
| `GET`, `PATCH /api/v1/skills/{id}`            | Read or change (staff only) a skill                                                                                                                                                                                                                                                                                                                                                                                   |

Deleting isn't offered through the API yet.

- **Lists** (except `GET /context-notes`) take `limit` (default 25, at most 100) and `offset`, and return
  `{"count": <all matches>, "items": [...]}`.
- **PATCH** changes only the fields sent.
- **`creation_source`** in companies, jobs and skills is `manual` (added in the
  app or the admin), `api` (added through the API) or `mcp` (added by an AI agent through
  the [MCP server](#mcp-server)). It's read-only: it's set when the record is
  created and ignored in request bodies.
- **`posting_url`** is saved without tracking parameters, as on the site.
- **`description_format`** is `text` (the default) or `html`. HTML keeps only
  formatting tags and web or mail links. A description sent without a format is
  taken as plain text.
- **Imported postings:** jobs also have `location_text` (the place as the posting
  wrote it), `employment_type`, `department` and `posted_at`. Jobs imported by an
  external app also have `source_job_id`, `source_snapshot`,
  `posting_active`, `posting_closed_at` and `source_synced_at`. `GET /jobs`
  filters by `source_job_id`.
- **`POST /api/v1/jobs/{id}/sync`** replaces the job's title, description,
  location, workplace and employment type, department, posted date and whether
  the posting is open with the values sent, **including ones you edited**. Empty
  values change nothing. `skills` (IDs or names) replaces the job's skills too;
  unknown ones are left out, and if none are known the job keeps its skills. The job must have the `source_job_id` sent, or none yet
  and the same posting link (it's then linked).
- **`hiring_system`** in jobs is the applicant tracking system the posting link
  belongs to, such as `"Greenhouse"`, or `null` if there's no link or it isn't
  recognised. It's read-only.
- **Validation** is the same as the site's forms: unique company and skill
  names (ignoring case), valid URLs, and a minimum salary no higher than the
  maximum.
- **Other users' records** (jobs, and contacts in the app) are answered with
  404, as if they didn't exist. Companies and skills are shared: anyone can
  read them, only staff can add or change them (403 otherwise).

Adding a job:

```powershell
$job = @{
  company_name = "Acme Robotics"   # or "company": "<a company ID>"
  title = "Platform Engineer"
  workplace_type = "remote"        # "", "in_office", "hybrid" or "remote"
  salary_min = 140000
  salary_max = 170000
  skills = @("Python", "Kubernetes")
  status = "applied"               # leave out for a job you haven't applied to
} | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/jobs -Method Post `
  -Headers $headers -ContentType "application/json" -Body $job
```

- **`company_name`** is matched to an existing company ignoring case. Unknown
  names are refused, never created, since only staff add companies.
- **`skills`** are names (ignoring case) or IDs of existing skills. Unknown
  skills are refused, since only staff add skills.
- **`status`** is one of `applied`, `responded`, `interviewing`, `offer`,
  `closed` or `ignored`. Each change, on create or PATCH, is added to the job's
  status history, as on the site.

**Errors** are JSON with a `detail` message (the token endpoint uses OAuth's
format instead, described above):

| Status | Meaning                                                                                             |
| ------ | --------------------------------------------------------------------------------------------------- |
| 400    | The body isn't valid JSON                                                                           |
| 401    | No access token, or one that's wrong, expired or revoked (with a `WWW-Authenticate: Bearer` header) |
| 403    | Staff only (adding or changing skills)                                                              |
| 404    | No such record, or it isn't yours                                                                   |
| 409    | Clashed with a record saved at the same moment; try again                                           |
| 422    | Invalid fields: `errors` lists each field's messages, e.g. `{"title": ["Field required"]}`          |

### Running the API on its own

`DJANGO_ROLE` sets what a process serves:

- **`web`** (the default) serves the site with the API at `/api/v1/`.
- **`api`** serves only the API: no pages, admin, sessions or CSRF.
- **`mcp`** is the [MCP server](#mcp-server), run with uvicorn.

To try the API-only process locally, next to the site:

```powershell
$env:DJANGO_ROLE = "api"; python manage.py runserver 8001; Remove-Item Env:DJANGO_ROLE
```

Both processes can share the SQLite file: the database runs in WAL mode, so
one can read while the other writes, and writers wait their turn for up to 20
seconds. This works on one machine (not on a network drive). When the web app
and API move to separate machines, switch both to PostgreSQL (see
[Using PostgreSQL](#using-postgresql)).

## MCP server

The MCP server (the `mcp_server` app) lets AI agents work with your jobs,
companies and skills, and read what they need to fill in applications for you: anything that speaks the
[Model Context Protocol](https://modelcontextprotocol.io/), such as Claude
Code or Claude Desktop. Its tools call the same code as the API, so they
follow the same rules (validation, ownership, staff-only companies and skills) and records
they create are marked `mcp`.

| Tool                                                             | Does                                                                                                                                                                   |
| ---------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `get_application_context`                                        | Your profile, resume and Context notes, and a job given as `application_id`, like `GET /api/v1/application-context`                                                    |
| `list_context_notes`                                             | Your Context notes, oldest first; `title` finds the ones with exactly that title, like `GET /api/v1/context-notes`                                                     |
| `get_context_note`, `create_context_note`, `update_context_note` | Read, add or change a Context note, like `GET`, `POST` and `PATCH /api/v1/context-notes` (`update_context_note` changes only the fields given)                         |
| `list_jobs`                                                      | Your jobs, filtered like `GET /api/v1/jobs` (`q`, `status`, `company`, `posting_url`, paging)                                                                          |
| `get_job`, `create_job`, `update_job`                            | Read, add or change a job (`update_job` changes only the fields given)                                                                                                 |
| `set_job_status`                                                 | Set a job's status, added to its status history                                                                                                                        |
| `record_application`                                             | After you've submitted an application: save the resume and cover letter PDFs sent (base64) and their text, link them to the job's application and mark the job applied |
| `get_application_documents`                                      | The documents and cover letter text recorded for a job (`include_content` adds the PDFs)                                                                               |
| `get_resume_file`                                                | The resume PDF you last uploaded, or null                                                                                                                              |
| `list_companies`, `get_company`                                  | The shared companies (job counts are your own jobs)                                                                                                                    |
| `create_company`, `update_company`                               | Add or change a company: listed only to staff                                                                                                                          |
| `list_skills`, `get_skill`                                       | The shared skills                                                                                                                                                      |
| `create_skill`, `update_skill`                                   | Add or change a skill: listed only to staff                                                                                                                            |

Nothing can be deleted. A failure comes back as a tool error with the API's
message (invalid fields listed one by one, not found, staff only), so the agent
can correct itself.

`record_application` follows these rules:

- It marks the job applied if it hasn't been applied to or was ignored. A job
  further along (responded, interviewing, offer) keeps its status, and a
  closed one is refused with nothing changed.
- It all happens or none of it does: if anything fails, the saved PDFs are
  deleted again and no record is changed.
- Each PDF must start with `%PDF-` and be at most 5 MB; the cover letter text
  at most 20,000 characters. File names are cleaned (no path separators or
  control characters) and end in `.pdf`.
- A document that's sent replaces the application's link to the one before,
  which stays in your files. A document left out, or empty cover letter text,
  keeps what was recorded before.
- The application is the job's latest one, the one its status comes from.

Requests to the MCP server can be up to 16 MB (`MAX_MCP_REQUEST_BYTES` in
`tracker/application_documents.py`), so a call can carry both PDFs; the MCP
SDK's default is 4 MiB. The site and the API accept request bodies of the same
size (`DATA_UPLOAD_MAX_MEMORY_SIZE` in the settings, not Django's default 2.5
MB), for `POST /api/v1/jobs/{id}/application/record`. A reverse proxy in front of it must allow as much (see
`kubernetes/ingress.yaml`).

### Running it

It's a separate process, served by uvicorn at `/mcp` (Streamable HTTP), next
to the site:

```powershell
$env:DJANGO_ROLE = "mcp"; uvicorn mcp_server.asgi:app --port 8002; Remove-Item Env:DJANGO_ROLE
```

Then add it to your MCP client, e.g. Claude Code:

```powershell
claude mcp add --transport http job-tracker http://localhost:8002/mcp
```

The first time the client connects, it opens your browser. Log in to Job
Tracker if you aren't already, check the app's name and where it sends you
back to, and choose **Allow**. The client then keeps itself logged in.

### How agents log in (OAuth 2.0)

The web app is the OAuth authorization server, as the MCP spec asks:

1. The MCP server answers a request without a token with 401 and a
   `WWW-Authenticate` header pointing to its protected resource metadata
   (`/.well-known/oauth-protected-resource/mcp`, RFC 9728), which names the web
   app as the authorization server.
2. The client reads the web app's metadata
   (`/.well-known/oauth-authorization-server`, RFC 8414) and registers itself
   at `POST /api/v1/oauth/register` (dynamic client registration, RFC 7591). It
   gets a `client_id` and no secret: clients are public. Redirect URIs must be
   https, or http on localhost (any port).
3. It opens `/oauth/authorize/` with a PKCE `code_challenge` (S256 only) and
   the MCP server's URL as `resource`. You log in and allow or deny it on the
   consent page, which sends the browser back with a one-time code (valid for
   5 minutes) and the issuer (`iss`, RFC 9207).
4. It swaps the code at `POST /api/v1/oauth/token`
   (`grant_type=authorization_code`, with its `code_verifier` and `client_id`)
   for an access token (15 minutes) and a refresh token, then refreshes them
   like any API grant, sending its `client_id`.

- **Separate from API tokens:** these grants are listed under **Connected
  apps** on the API tokens page, where **Disconnect** ends an app's access
  straight away. Their tokens work only with the MCP server, and tokens from
  the API tokens page only with the API (the MCP spec forbids accepting tokens
  issued for another service).
- **Copied codes and tokens:** a code, like a refresh token, works once.
  Sending a used one again revokes the access it gave.
- **Unused clients:** a registered client that's never allowed in is deleted
  after a day (not those registered with `register_api_client`).
- **Rate limits:** the token endpoint allows 30 requests a minute per client
  address, and registration 10 an hour per address and 100 an hour in total
  (`OAUTH_RATE_LIMITS` in the settings). Every request counts, valid or not;
  more get a 429 with `error: "too_many_requests"` and a `Retry-After` header.
  The counts are kept in the database, so all processes share them. Behind a
  reverse proxy, set `DJANGO_TRUSTED_PROXY_COUNT`, or every client shares the
  proxy's address and so one limit.
- **Browsers:** the metadata, registration and token endpoints allow any
  origin (they use no cookies). The MCP server refuses requests with an
  `Origin` header other than those in `DJANGO_MCP_ALLOWED_ORIGINS`, and a
  `Host` other than its own or `DJANGO_ALLOWED_HOSTS`, guarding against DNS
  rebinding.

| Variable                       | Default                     | Purpose                                                                                                                                |
| ------------------------------ | --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `DJANGO_OAUTH_ISSUER`          | `http://localhost:8000`     | The web app's public origin, as clients reach it. **Set it** in production, with https                                                 |
| `DJANGO_MCP_RESOURCE_URL`      | `http://localhost:8002/mcp` | The MCP server's public URL, ending in its path. **Set it** in production, with https                                                  |
| `DJANGO_MCP_ALLOWED_ORIGINS`   | none                        | Comma-separated browser origins allowed to call the MCP server (web-based clients only)                                                |
| `DJANGO_TRUSTED_PROXY_COUNT`   | `0`                         | Reverse proxies in front of the app, so rate limits read the client's address from `X-Forwarded-For`                                   |
| `DJANGO_BEHIND_HTTPS_PROXY`    | `0`                         | `1` behind a proxy that terminates HTTPS: trusts its `X-Forwarded-Proto` and sends cookies over HTTPS only                             |
| `DJANGO_SESSION_COOKIE_DOMAIN` | none (this host only)       | Also send the login cookie to every host under this domain, e.g. `home.example.com`, so another app there can use the login. See below |

By default the login cookie goes only to the host the site is served from. Setting
`DJANGO_SESSION_COOKIE_DOMAIN` shares it with every host under that domain, and any of
them can then act as the logged-in user. Choose the narrowest domain that covers both
sites: serving the other app from `importer.tracker.example.com` lets it be
`tracker.example.com` rather than `example.com`. Setting or removing it logs everyone out.
The other app needs `DJANGO_SHARED_LOGIN=1` and the same `DJANGO_SECRET_KEY`.

All processes need the first two: the web app and the API (which serves the
token endpoint too) check the `resource` clients send against them.

## Using PostgreSQL

The app uses SQLite unless `DJANGO_DATABASE_URL` is set to a PostgreSQL URL:

```
postgres://<user>:<password>@<host>:<port>/<database>
postgres://<user>:<password>@<host>:<port>/<database>?sslmode=require
```

- **Driver:** query parameters such as `sslmode` go to the PostgreSQL driver
  ([psycopg](https://www.psycopg.org/psycopg3/)), which is installed with the
  app's requirements.
- **Special characters:** URL-encode any in the password (`@` as `%40`, for
  example).
- **Connections:** they're kept open for reuse for 60 seconds, or
  `DJANGO_DB_CONN_MAX_AGE` seconds (`0` closes them after each request). A
  dropped connection is replaced instead of failing a request.
- **Other URLs:** anything other than a PostgreSQL URL stops the app with an
  error.

With PostgreSQL, the database takes the place of the SQLite file only:
uploaded files are stored separately (below).

### In development

Run PostgreSQL in Docker (or install it), point the app at it and create the
tables:

```powershell
docker run -d --name job-hunter-web-pg -p 127.0.0.1:5432:5432 `
  -e POSTGRES_USER=job_hunter_web -e POSTGRES_PASSWORD=job_hunter_web -e POSTGRES_DB=job_hunter_web `
  -v job-hunter-web-pg-dev:/var/lib/postgresql/data postgres:17
$env:DJANGO_DATABASE_URL = "postgres://job_hunter_web:job_hunter_web@localhost:5432/job_hunter_web"
python manage.py migrate
python manage.py createsuperuser
python manage.py tailwind runserver
```

To go back to SQLite, clear the variable (`Remove-Item Env:DJANGO_DATABASE_URL`).
The two databases are separate: switching doesn't copy records between them.

Running the tests on PostgreSQL needs a user that may create databases (the
test runner creates and drops `test_<database>`). The Docker image's user can.
`./scripts/test-postgres.ps1` (Windows) or `./scripts/test-postgres.sh` (Linux
and macOS) starts a throwaway PostgreSQL container, runs the tests against it
and removes it. Both take a port (`-Port 55433` or `--port 55433`; 55432 by
default) and test labels to pass on, such as `tracker.tests.test_jobs`. If the
shell script isn't executable after a checkout, run it with
`bash scripts/test-postgres.sh`.

### In production

- **Database server:** use a managed PostgreSQL service, or run PostgreSQL in its
  own container (the Compose `postgres` profile, below).
- **TLS:** add `?sslmode=require` to the URL when the database is on another
  machine.
- **Database user:** give the app its own user, which owns the app's database but
  isn't a superuser.
- **Migrations:** run on start by the `web` container only, as with SQLite.
- **Backups:**

  ```powershell
  pg_dump --format=custom --file=job_hunter_web.dump $env:DJANGO_DATABASE_URL
  pg_restore --clean --if-exists --dbname=$env:DJANGO_DATABASE_URL job_hunter_web.dump
  ```

  Back up the uploaded files too: `DJANGO_MEDIA_ROOT`, or the S3 bucket.

## Uploaded files in S3

Resumes, profile photos and other uploads are kept in `DJANGO_MEDIA_ROOT` unless
`DJANGO_S3_BUCKET` is set, which puts them in S3-compatible storage instead: AWS
S3, [SeaweedFS](https://github.com/seaweedfs/seaweedfs) or another service. Keep
the bucket private. The app serves the files itself, after checking who is
asking, so browsers never connect to the bucket.

| Variable                      | Purpose                                                              |
| ----------------------------- | -------------------------------------------------------------------- |
| `DJANGO_S3_BUCKET`            | The bucket, which must exist                                         |
| `DJANGO_S3_ENDPOINT_URL`      | The service, e.g. `http://s3:8333`; leave unset for AWS              |
| `DJANGO_S3_REGION`            | The region (default `us-east-1` with an endpoint)                    |
| `DJANGO_S3_ADDRESSING_STYLE`  | `path`, `virtual` or `auto` (default `path` with an endpoint)        |
| `DJANGO_S3_ACCESS_KEY_ID`     | Access key; without keys, the usual `AWS_*` variables or an IAM role |
| `DJANGO_S3_SECRET_ACCESS_KEY` | Secret key                                                           |

For Docker Compose, the `s3` profile runs SeaweedFS (see the top of
`compose.yaml`); for Kubernetes, see
[Uploads in S3](kubernetes/README.md#uploads-in-s3).

To move existing files, set the variables and run this where
`DJANGO_MEDIA_ROOT` still holds them (with Compose, `docker compose exec web`):

```powershell
python manage.py migrate_uploads --dry-run  # report only
python manage.py migrate_uploads
```

Files keep their names, so the database doesn't change. It's safe to run again,
and the originals are kept. Until a file is copied, downloading it gives a "not
found" page.

`./scripts/test-s3.ps1` (Windows) or `./scripts/test-s3.sh` (Linux and macOS)
runs the tests with uploads in a throwaway SeaweedFS container.

## Docker

```powershell
docker build -t job-hunter-web .
docker run -d --name job-hunter-web -p 8000:8000 `
  -e DJANGO_SECRET_KEY="<a long random string>" `
  -v job-hunter-web-data:/app/data `
  job-hunter-web
docker exec -it job-hunter-web python manage.py createsuperuser
```

Then open http://localhost:8000/admin/. The SQLite database is stored in the
`job-hunter-web-data` volume, so it survives container rebuilds.

### Web app, API and MCP server in separate containers

The Dockerfile has three targets: `web` (the default, the site with the API),
`api` (only the API, without the site's stylesheet build) and `mcp` (the
[MCP server](#mcp-server)). `compose.yaml` runs all three, sharing the
`job-hunter-web-data` volume:

```powershell
$env:DJANGO_SECRET_KEY = "<a long random string>"
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

The site is at http://localhost:8000/, the API-only container at
http://localhost:8001/api/v1/ and the MCP server at http://localhost:8002/mcp.
Only `web` runs migrations. `api` and `mcp` start once `web` is healthy, and
refuse to start while the database has migrations they haven't applied. When
the site and the MCP server are served under other names (e.g. behind a proxy
with HTTPS), set `DJANGO_OAUTH_ISSUER` and `DJANGO_MCP_RESOURCE_URL` for all
three.

With PostgreSQL, the `postgres` profile adds a database container. It keeps its
data on the `job-hunter-web-pg` volume and is reachable only from the app's
containers. Set its password, and the URL both containers connect with:

```powershell
$env:DJANGO_SECRET_KEY = "<a long random string>"
$env:POSTGRES_PASSWORD = "<a password>"
$env:DJANGO_DATABASE_URL = "postgres://job_hunter_web:<the password>@db:5432/job_hunter_web"
docker compose --profile postgres up -d --build
```

To use a PostgreSQL server elsewhere, such as a managed one, set only
`DJANGO_DATABASE_URL` to that server and leave out the profile.

| Variable                 | Default in container                 | Purpose                                                                     |
| ------------------------ | ------------------------------------ | --------------------------------------------------------------------------- |
| `DJANGO_SECRET_KEY`      | insecure dev key                     | **Set this** for anything beyond local testing                              |
| `DJANGO_DEBUG`           | `0`                                  | `1` enables debug mode                                                      |
| `DJANGO_ALLOWED_HOSTS`   | `localhost,127.0.0.1`                | Comma-separated hostnames the app will serve                                |
| `DJANGO_DB_PATH`         | `/app/data/db.sqlite3`               | SQLite database file location                                               |
| `DJANGO_DATABASE_URL`    | none (SQLite)                        | A PostgreSQL URL, to use PostgreSQL instead of SQLite                       |
| `DJANGO_DB_CONN_MAX_AGE` | `60`                                 | Seconds a PostgreSQL connection is kept open for reuse                      |
| `DJANGO_MEDIA_ROOT`      | `/app/data/uploads`                  | Folder where uploaded files are stored                                      |
| `DJANGO_ROLE`            | `web` (`api`, `mcp` in those images) | `web` serves the site and the API; `api` only the API; `mcp` the MCP server |

## Kubernetes

`kubernetes/` has manifests for running the web app, the API and the MCP
server as Deployments in a Kubernetes cluster, with PostgreSQL. See
[kubernetes/README.md](kubernetes/README.md).
