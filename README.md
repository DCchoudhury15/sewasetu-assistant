# Sewa Setu: Old Age Pension Portal, agent-ready

Department of Social Welfare, Government of Purvanchal.

The portal for the state Old Age Pension (Rs 250 a month for residents aged 60 and
above), plus two MCP servers so that any AI assistant can help a citizen apply and
follow up, and help a block officer work her queue. An assistant is just another
counter: it goes through the same rules and the same database as the web form, and
can do nothing the counter would not.

**Live:** https://sewasetu.172-198-163-70.sslip.io (Azure, India South Central). Citizen
MCP `https://sewasetu.172-198-163-70.sslip.io/mcp/citizen`, officer MCP
`https://sewasetu.172-198-163-70.sslip.io/mcp/officer`, evals at
`/eval-dashboard`, OTPs at `/__gateway/`.

| Address | Who | What |
|---|---|---|
| `/` | citizens | the web form, status page (`/status`) |
| `/assistant` | citizens, CSC operators | how to apply with an AI assistant |
| `/admin` | officers | dashboard, queue, decisions |
| `/mcp/citizen` | a citizen's assistant | apply, status, withdraw, sign out |
| `/mcp/officer` | an officer's assistant | queue, case checks, age proof, decide |
| `/eval-dashboard` | anyone | the invented people we tested with, and the results |
| `/__gateway/` | testers | simulated SMS inbox (OTPs appear here) |

## Running locally

```
cp .env.example .env      # set ADMIN_PASSWORD and SECRET_KEY (32+ characters)
docker compose up --build
```

Everything is served by Caddy on port 80 (http://localhost). The first start loads
the 100k-row seed, which takes a few minutes. Database changes in `app/migrations/`
are applied automatically before the web server starts.

Settings (`.env`):

| Setting | Meaning |
|---|---|
| `PUBLIC_BASE_URL` | the address people use; stamped into sign-in tokens |
| `SITE_ADDRESS` | the domain on a server (Caddy then gets HTTPS by itself), `:80` locally |
| `SECRET_KEY` | signs the session cookie; required, never in the code |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | the department administrator (all blocks) |
| `AGENT_PILOT_BLOCKS` | blocks where applying through an assistant is open (default Sonari, Rajapara, Namti) |
| `SCHEME_DEADLINE` | end of the application window, IST, `YYYY-MM-DD HH:MM`; empty means `config/app.ini` |

Block officers have their own accounts and see only their blocks:

```
docker compose exec app python manage_officers.py add rina.hazarika "Rina Hazarika" Sonari
docker compose exec app python manage_officers.py list
```

Deploying on a server: see [DEPLOY.md](DEPLOY.md). Why it is built this way: see
[DESIGN.md](DESIGN.md).

## Connecting an assistant

Any MCP client that supports streamable HTTP and OAuth can connect. With Claude Code:

```
claude mcp add --transport http sewasetu https://<host>/mcp/citizen
claude mcp add --transport http sewasetu-officer https://<host>/mcp/officer
```

The first call gets `401` with a pointer to the portal's sign-in. The person signs in
on the portal's own page (citizen: mobile and OTP; officer: username and password)
and presses Allow. The assistant never sees the OTP or the password; it gets a token
for that one person and that one server.

**Citizen tools** (every tool acts only for the mobile that signed in):

| Tool | Does |
|---|---|
| `scheme_info` | official facts: amount, who can apply, documents, window, pilot blocks |
| `find_block` | village to block, and whether the assistant can apply there |
| `check_eligibility` | age, block and window, before collecting everything |
| `age_proof_upload_link` | one-time link to upload a phone photo (or `curl -F` a file) |
| `upload_age_proof` | upload a small file directly (base64) |
| `preview_application` | checks everything with the portal's rules; returns problems, or a summary and a confirmation id |
| `submit_application` | submits exactly what was previewed, after the applicant's own yes to the declaration |
| `my_application` | status in words, decision date, reason if rejected (portal and counter applications too) |
| `withdraw_application` | withdraws a pending application |
| `sign_out` | ends the sign-in at once (shared phones, kiosks) |

**Officer tools** (only her blocks, only pilot blocks):

| Tool | Does |
|---|---|
| `my_queue`, `queue_summary` | what is waiting, closest to deemed approval first |
| `get_case` | the case with checks done: age on the day of applying, age proof on file, IFSC that can take DBT, bank account or same person already a pensioner |
| `view_age_proof` | the document, for the model to read |
| `decide` | approve or reject one case, with a reason code for a rejection, recorded against her username |
| `sign_out` | ends the sign-in |

## The rules, and where they live

All in `app/app.py`, used by the web form and both MCP servers:

- `validate_application()`: 60 or above (IST date), required fields, gender and
  marital status from the form's lists, valid IFSC that is not a merged bank's dead
  code, length limits, a real birth date, age proof present, window open.
- `create_application()`: under a lock, one live application per mobile and per
  person (same name and date of birth); unique application number; records the channel.
- `store_age_proof()`: JPG, PNG or PDF that really is one, up to 5 MB, stored under a
  name the portal makes.
- `issue_otp()` / `check_otp()`: five tries, one use, five codes per 15 minutes.
- `decide_application()`: one pending case in the officer's block, a reason for every
  rejection, never approve someone under 60, SMS to the applicant.

A nightly job (`app/scripts/deemed_approval.py`, cron in the `scheduler` container, 02:00
IST) deems approved any application still pending after the 15-day statutory SLA.

## Evals

`evals/` plays invented people against the MCP servers through Claude Code (headless,
small model, limited turns), signed in through the real OAuth flow, then checks the
portal's database. Results are written to `app/eval_results/` and shown at
`/eval-dashboard`.

```
python3 -m venv .venv && .venv/bin/pip install "mcp==1.30.0" pillow httpx
cd evals && ../.venv/bin/python run_evals.py --base http://localhost
```

Unit and flow tests (inside the app container; they use mobiles starting with 5 and
clean up):

```
docker compose exec app python -m unittest discover -s tests -v
```

## Layout

```
app/            portal (Flask), MCP servers, templates, migrations, tests
  app.py          the portal and the shared rules
  oauth.py        OAuth 2.1 authorization server
  mcp_citizen.py  citizen MCP server
  mcp_officer.py  officer MCP server
  mcp_common.py   token check and helpers shared by both
evals/          personas, eval runner, smoke tests
scripts/        server setup, .env generation, backup
seed/           seed.sql, production data snapshot
smsgw/          simulated SMS gateway
Caddyfile       one public address, HTTPS
```

## Sign-in for other applications (OAuth 2.1)

Sewa Setu is an OAuth 2.1 authorization server. A third-party application can act for
a citizen (scope `citizen`) or a block officer (scope `officer`) once that person signs
in on the portal and approves it.

- Discovery: `/.well-known/oauth-authorization-server` (RFC 8414); each MCP server
  publishes `/.well-known/oauth-protected-resource/mcp/<citizen|officer>` (RFC 9728)
- Registration: `/oauth/register` (RFC 7591), or a client ID metadata document URL as `client_id`
- Authorization: `/oauth/authorize` (code with PKCE S256; the `resource` becomes the
  token's audience, RFC 8707)
- Tokens: `/oauth/token`. RS256 JWTs. A sign-in has an absolute end: 2 hours for a
  citizen, 8 for an officer. Access tokens last 20 / 30 minutes; refresh tokens rotate
  within the sign-in and never extend it.
- Sign-out: `/oauth/revoke` (RFC 7009), the status portal's **Connected applications**,
  or the assistant's `sign_out`. Ending a sign-in stops its access tokens at once
  (each token carries the sign-in id, checked on every call).
- Keys: `/.well-known/jwks.json`

Long-lived program tokens for unattended use are issued (and revoked) by the
administrator at `/admin/tokens`.
