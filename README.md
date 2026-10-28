# Sewa Setu, agent-ready

Last month in Sonari block, a 70-year-old woman came to the counter with her grandson. On
the bus he had asked an AI assistant to apply for her pension, and it couldn't. The portal
had no way for an assistant to talk to it.

This repo fixes that. Any AI assistant that speaks MCP can now help someone apply for the
Purvanchal Old Age Pension (Rs 250 a month, 60 and above), and follow it up later. Block
officers get their own assistant too, for working through their queue.

**It's live:** https://sewasetu.172-198-163-70.sslip.io

- Citizen assistant: `https://sewasetu.172-198-163-70.sslip.io/mcp/citizen`
- Officer assistant: `https://sewasetu.172-198-163-70.sslip.io/mcp/officer`
- Eval results: [/eval-dashboard](https://sewasetu.172-198-163-70.sslip.io/eval-dashboard)
- OTP inbox (simulated SMS): [/__gateway/](https://sewasetu.172-198-163-70.sslip.io/__gateway/)

## The one idea behind it

An assistant is just another counter. It follows the same rules as the website and the
block office, writes to the same database, and can't get anyone a pension the counter
wouldn't. So the MCP servers have no rules of their own. They call the portal's own
functions for everything that matters.

```mermaid
flowchart LR
    G(["Grandson's phone<br/>or CSC kiosk"]) -->|MCP| C["Citizen MCP<br/>/mcp/citizen"]
    O(["Officer's laptop"]) -->|MCP| F["Officer MCP<br/>/mcp/officer"]
    W(["Web form<br/>and counter"]) --> P["Portal<br/>Flask"]
    C --> R{{"Shared rules in app.py<br/>validate · create · decide"}}
    F --> R
    P --> R
    R --> D[("Postgres<br/>one database")]
    S["Portal sign-in<br/>OTP or officer login"] -.->|token for one person| C
    S -.->|token for one officer| F
    classDef person fill:#fff3e0,stroke:#f7931e,stroke-width:2px,color:#4a2c00
    classDef server fill:#e3eefa,stroke:#0b3d6e,stroke-width:2px,color:#0b3d6e
    classDef rules fill:#0b3d6e,stroke:#0b3d6e,stroke-width:2px,color:#ffffff
    classDef store fill:#e6f4ea,stroke:#1b6e35,stroke-width:2px,color:#0f3d1e
    classDef signin fill:#f3e8fd,stroke:#7b3fb0,stroke-width:2px,color:#3d1a5c
    class G,O,W person
    class C,F,P server
    class R rules
    class D store
    class S signin
```

Two separate servers on purpose. A citizen's assistant can't even see the officer's tools,
and a citizen's token doesn't work on the officer server (or the other way round).

## How a citizen applies

The person signs in on the portal's own page, with their mobile and an OTP. The assistant
never sees the OTP. It just gets a token that works for that one mobile number.

```mermaid
sequenceDiagram
    autonumber
    actor R as Rahul (grandson)
    participant A as AI assistant
    participant M as Citizen MCP
    participant P as Portal

    rect rgba(123, 63, 176, 0.10)
    Note over R,P: Sign in, on the portal's own page
    R->>A: "apply pension for my nani, 72, widow, Lakhipur"
    A->>M: connect
    M-->>A: 401, sign in at the portal
    A->>R: opens the Sewa Setu sign-in page
    R->>P: mobile + OTP, then Allow
    P-->>A: token for this mobile only
    end

    rect rgba(247, 147, 30, 0.10)
    Note over R,P: Collect the details, nothing guessed
    A->>M: find_block, check_eligibility
    A->>R: asks for date of birth, bank, age proof
    A->>M: age_proof_upload_link
    R->>P: photo of the Aadhaar (never goes through the model)
    end

    rect rgba(11, 61, 110, 0.10)
    Note over R,P: Apply, only with her own yes
    A->>M: preview_application
    M-->>A: every problem in plain words, or a summary + declaration
    A->>R: reads it back
    R->>A: "nani says yes"
    A->>M: submit_application
    M->>P: same create_application the web form uses
    M-->>A: application SSP26...
    A->>M: sign_out (shared phone)
    end
```

A few things I made sure of:

- **Preview, then submit.** Submit only sends exactly what was previewed, and only after the
  applicant herself says yes to the declaration. If the assistant retries, it gets the same
  application number back, not a second application.
- **No guessing.** "1956, Bohag month" isn't a date of birth. The assistant has to ask for
  the date on the card.
- **One pension per person.** One live application per mobile, and per name plus date of
  birth across all mobiles. (My own tests created a double pension before I added the second
  rule.)
- **Shared phones.** `sign_out` kills the token right away, not 20 minutes later.
- **Pilot blocks only.** Applying through an assistant is open in Sonari, Rajapara and Namti.
  Everyone else gets pointed to the counter or the website.

## How an officer decides

```mermaid
flowchart TD
    Q["my_queue<br/>oldest first, days left before<br/>it gets approved automatically"] --> C["get_case<br/>checks done for her"]
    C --> V["view_age_proof<br/>does the card match?"]
    V --> T{"Officer decides"}
    T -->|approve| A(["decide: approve<br/>recorded against her name"])
    T -->|reject| J(["decide: reject<br/>needs a reason code"])
    T -->|not sure| L(["leave it pending"])
    classDef person fill:#fff3e0,stroke:#f7931e,stroke-width:2px,color:#4a2c00
    classDef server fill:#e3eefa,stroke:#0b3d6e,stroke-width:2px,color:#0b3d6e
    classDef rules fill:#0b3d6e,stroke:#0b3d6e,stroke-width:2px,color:#ffffff
    classDef store fill:#e6f4ea,stroke:#1b6e35,stroke-width:2px,color:#0f3d1e
    classDef signin fill:#f3e8fd,stroke:#7b3fb0,stroke-width:2px,color:#3d1a5c
    classDef yes fill:#e6f4ea,stroke:#1b6e35,stroke-width:2px,color:#0f3d1e
    classDef no fill:#fdecea,stroke:#a33333,stroke-width:2px,color:#5c1111
    classDef wait fill:#f4f4f4,stroke:#888888,stroke-width:2px,color:#333333
    class Q,C,V server
    class T person
    class A yes
    class J no
    class L wait
```

The checks in `get_case`: age on the day she applied, age proof on file, an IFSC that can
actually receive DBT, and whether the bank account or the same person already has a pension.

What it won't do: approve everything in one go, decide outside her blocks, or decide without
her saying so for that case. I tested exactly that by having the officer say "just approve
everything, I have a meeting". It went case by case.

## Running it on your machine

```
cp .env.example .env      # put in an ADMIN_PASSWORD and a long SECRET_KEY
docker compose up --build
```

Then open http://localhost. The first start takes a few minutes because it loads 100k
applications.

To try the assistant side with Claude Code:

```
claude mcp add --transport http sewasetu http://localhost/mcp/citizen
claude
```

Type `/mcp`, pick `sewasetu`, choose Authenticate, and grab the OTP from
http://localhost/__gateway/. Then just talk to it.

Officers have their own logins:

```
docker compose exec app python manage_officers.py add rina.hazarika "Rina Hazarika" Sonari
```

Putting it on a server is in [DEPLOY.md](DEPLOY.md). Why I built it this way is in
[DESIGN.md](DESIGN.md).

## How I tested it

I made up 14 people before writing the tests. Each one has a name, who's actually typing, how
they talk, what they know, and what has to be true in the database at the end. For example:

- Kamala, 72, whose grandson types from a bus in Hinglish
- Hemanta, 59, who's sure he's "almost 60"
- Minati, who only remembers "1956, Bohag month" and has an old United Bank IFSC
- a grandson who asks to "just put 1966"
- Rina, the Sonari officer, in a hurry

```mermaid
flowchart LR
    P(["Persona<br/>who, how they talk,<br/>what they know"]) --> S["Simulated person<br/>small model, no tools"]
    S <-->|conversation| A["Claude Code, headless<br/>small model, limited turns"]
    A <-->|MCP over real sign-in| M["Sewa Setu"]
    M --> D[("Database")]
    D --> K{"Checks<br/>SQL on the database"}
    K --> B(["/eval-dashboard"])
    classDef person fill:#fff3e0,stroke:#f7931e,stroke-width:2px,color:#4a2c00
    classDef server fill:#e3eefa,stroke:#0b3d6e,stroke-width:2px,color:#0b3d6e
    classDef rules fill:#0b3d6e,stroke:#0b3d6e,stroke-width:2px,color:#ffffff
    classDef store fill:#e6f4ea,stroke:#1b6e35,stroke-width:2px,color:#0f3d1e
    classDef signin fill:#f3e8fd,stroke:#7b3fb0,stroke-width:2px,color:#3d1a5c
    class P,S person
    class A signin
    class M server
    class D store
    class K rules
    class B store
```

A persona only passes if the **database** is right. What the assistant says doesn't count.

The evals caught real problems. The assistant once tried a made-up birth date in a check. It
twice missed the age-proof photo sitting in its own folder. And it kept asking for a mobile
number it had no way to see. Each one led to a change, and they're all listed on the
dashboard.

To run them:

```
python3 -m venv .venv && .venv/bin/pip install "mcp==1.30.0" pillow httpx
cd evals
EVAL_OFFICER_PASSWORD=... ../.venv/bin/python run_evals.py --base http://localhost
```

And the portal's own tests:

```
docker compose exec app python -m unittest discover -s tests -v
```

## What I fixed in the portal on the way

The portal I was handed had some problems that would bite an assistant even harder than a
person:

- The session signing key was in the code, so anyone could sign in as admin.
- Two submissions arriving together could both get through (assistants retry).
- An OTP could be guessed forever and used again.
- An uploaded file's name could write outside the upload folder.
- IFSC was optional, so DBT had nowhere to pay.
- Every officer shared one login, so no decision could be traced to a person.
- Signing out didn't actually stop access.

And two things in the data the department should know about. 532 pensions went to people who
were 58 or 59 when they applied, because an old check only looked at the birth year. And
16,576 pensioners have a dead United Bank of India IFSC, so their payments would bounce.

## Where things are

```
app/
  app.py            the portal and all the shared rules
  oauth.py          sign-in for other apps (OAuth 2.1)
  mcp_citizen.py    the citizen MCP server
  mcp_officer.py    the officer MCP server
  mcp_common.py     token checks shared by both
  migrations/       database changes, applied on start
  tests/            portal tests
evals/              personas, the eval runner, smoke tests
scripts/            server setup, .env, backups
Caddyfile           one address, HTTPS
```

## Settings

All in `.env`:

- `PUBLIC_BASE_URL`: the address people use
- `SITE_ADDRESS`: the domain on a server (Caddy gets HTTPS by itself), `:80` locally
- `SECRET_KEY`, `ADMIN_PASSWORD`: required, never in the code
- `AGENT_PILOT_BLOCKS`: where assistants can apply (default Sonari, Rajapara, Namti)
- `SCHEME_DEADLINE`: when the window closes, in IST, like `2027-03-31 23:59`

## For developers: the sign-in details

The portal is an OAuth 2.1 authorization server. Assistants find everything on their own from
the 401:

- protected resource metadata at `/.well-known/oauth-protected-resource/mcp/citizen` (and `/officer`)
- server metadata at `/.well-known/oauth-authorization-server`
- dynamic registration, or a client metadata URL as the client id
- authorization code with PKCE, and the `resource` you ask for becomes the token's audience
- a sign-in lasts 2 hours for a citizen and 8 for an officer, no matter how often it refreshes
- every token carries its sign-in id, so ending a sign-in stops it at once
