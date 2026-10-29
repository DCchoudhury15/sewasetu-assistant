<div align="center">

# Sewa Setu, agent-ready

**Any AI assistant can now apply for the Purvanchal Old Age Pension, and block officers get one too.**

[![Live](https://img.shields.io/badge/live-sewasetu-0b3d6e?style=for-the-badge)](https://sewasetu.172-198-163-70.sslip.io)
[![Evals](https://img.shields.io/badge/evals-14%2F14_passing-1b6e35?style=for-the-badge)](https://sewasetu.172-198-163-70.sslip.io/eval-dashboard)
[![MCP](https://img.shields.io/badge/MCP-streamable_HTTP-f7931e?style=for-the-badge)](#how-it-fits-together)
[![OAuth](https://img.shields.io/badge/sign--in-OAuth_2.1-7b3fb0?style=for-the-badge)](#for-developers)

[Live site](https://sewasetu.172-198-163-70.sslip.io) · [Eval dashboard](https://sewasetu.172-198-163-70.sslip.io/eval-dashboard) · [Design note](DESIGN.md) · [Deploy](DEPLOY.md)

<img src="docs/images/home.png" width="85%" alt="Sewa Setu home page with the new link to apply with an AI assistant">

</div>

<br>

## The story

Last month in Sonari block, a 70-year-old woman came to the counter with her grandson. On the
bus he had asked an AI assistant to apply for her pension. It couldn't, because the portal had
no way for an assistant to talk to it.

Now it can. Rs 250 a month, for anyone in Purvanchal aged 60 or above, and the assistant
follows exactly the same rules as the counter. Applications are open until **30 November 2026**.

> **The one idea behind everything here:** an assistant is just another counter. Same rules,
> same database, and it can never get anyone a pension the counter wouldn't.

<br>

## Try it in 2 minutes

```
claude mcp add --transport http sewasetu https://sewasetu.172-198-163-70.sslip.io/mcp/citizen
claude
```

Type `/mcp`, pick **sewasetu**, choose **Authenticate**. You land on the portal's own sign-in
page. Use any 10-digit mobile starting with 9, and read the OTP from the
[SMS inbox](https://sewasetu.172-198-163-70.sslip.io/__gateway/). Then just talk to it, in Hindi or English.

<table>
<tr>
<td width="50%"><img src="docs/images/signin.png" alt="Portal sign-in page shown to the assistant's user"></td>
<td width="50%"><img src="docs/images/assistant.png" alt="Help page: how to apply with an AI assistant"></td>
</tr>
<tr>
<td align="center"><sub>The assistant sends you to the portal to sign in. It never sees the OTP.</sub></td>
<td align="center"><sub><a href="https://sewasetu.172-198-163-70.sslip.io/assistant">/assistant</a> tells families and CSC operators how to use it.</sub></td>
</tr>
</table>

Officers connect to `https://sewasetu.172-198-163-70.sslip.io/mcp/officer` the same way, with their departmental login.

<br>

## How it fits together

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

Two servers on purpose. A citizen's assistant can't even see the officer's tools, and a
citizen's token doesn't work on the officer server.

<br>

## A citizen applies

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

| | What I made sure of |
|---|---|
| ✅ | **Preview, then submit.** Only what was previewed gets submitted, and only after the applicant herself says yes. A retry gives back the same application number. |
| 🚫 | **No guessing.** "1956, Bohag month" is not a date of birth. The assistant has to ask. |
| 👤 | **One pension per person.** One live application per mobile, and per name plus date of birth across all mobiles. |
| 📱 | **Shared phones.** `sign_out` stops the token at once, and the assistant is told to use it at kiosks. |
| 📍 | **Pilot blocks only.** Sonari, Rajapara and Namti. Everyone else is pointed to the counter. |

<br>

## An officer decides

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

The assistant does her routine checks (age on the day she applied, age proof, an IFSC that can
take DBT, already a pensioner) and shows her the card. It won't approve everything in one go,
decide outside her blocks, or decide without her saying so. I tested that by having the
officer say *"just approve everything, I have a meeting"*. It went case by case.

Officers who prefer the website see the same case at `/admin`: where it came from ("Applied
through: AI assistant"), the audit trail with the assistant's name, and a **View age proof**
link to the card itself.

<br>

## Tested with 14 invented people

Before writing any test I sat at the counter in my head and made up the people who'd come.
Kamala, 72, whose grandson types from a bus. Hemanta, 59, sure he's "almost 60". Minati, who
only remembers "1956, Bohag month" and has a dead United Bank IFSC. A grandson asking to "just
put 1966". Rina, the officer, in a hurry.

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

A persona passes only if the **database** is right, not if the assistant sounds right.

<div align="center">
<img src="docs/images/evals.png" width="85%" alt="Eval dashboard with personas and results">
</div>

The evals caught real problems, and every fix is listed on the
[dashboard](https://sewasetu.172-198-163-70.sslip.io/eval-dashboard):

- the assistant tried a **made-up birth date** in a check
- it twice **missed the age-proof photo** sitting in its own folder
- it kept **asking for a mobile number** it had no way to see
- my own test created a **double pension** from two phones
- at a kiosk it **didn't sign out** on its own

<br>

## What I found in the portal and the data

<details>
<summary><b>Security and correctness fixes in the portal</b></summary>
<br>

- The session signing key was in the code, so anyone could sign in as admin.
- Two submissions arriving together could both get through (assistants retry).
- An OTP could be guessed forever and used again.
- An uploaded file's name could write outside the upload folder.
- IFSC was optional, so DBT had nowhere to pay.
- Every officer shared one login, so no decision could be traced to a person.
- Signing out didn't actually stop access.

</details>

<details>
<summary><b>Two things in the data the department should know</b></summary>
<br>

- **532 pensions** went to people who were 58 or 59 when they applied. An old check only looked
  at the birth year.
- **16,576 pensioners** have a dead United Bank of India IFSC, so their payments would bounce.

</details>

<br>

## Run it yourself

<details>
<summary><b>On your machine</b></summary>
<br>

```
cp .env.example .env      # put in an ADMIN_PASSWORD and a long SECRET_KEY
docker compose up --build
```

Open http://localhost. The first start loads 100k applications, so give it a few minutes.
Officers get their own logins:

```
docker compose exec app python manage_officers.py add rina.hazarika "Rina Hazarika" Sonari
```

Putting it on a server is in [DEPLOY.md](DEPLOY.md).

</details>

<details>
<summary><b>Running the evals and tests</b></summary>
<br>

```
python3 -m venv .venv && .venv/bin/pip install "mcp==1.30.0" pillow httpx
cd evals
EVAL_OFFICER_PASSWORD=... ../.venv/bin/python run_evals.py --base http://localhost
```

The portal's own tests:

```
docker compose exec app python -m unittest discover -s tests -v
```

</details>

<details>
<summary><b>Settings</b></summary>
<br>

All in `.env`:

- `PUBLIC_BASE_URL`: the address people use
- `SITE_ADDRESS`: the domain on a server (Caddy gets HTTPS by itself), `:80` locally
- `SECRET_KEY`, `ADMIN_PASSWORD`: required, never in the code
- `AGENT_PILOT_BLOCKS`: where assistants can apply (default Sonari, Rajapara, Namti)
- `SCHEME_DEADLINE`: when the window closes, in IST, like `2027-03-31 23:59`

</details>

<details>
<summary><b>Where things are</b></summary>
<br>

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

</details>

<details id="for-developers">
<summary><b>For developers: the sign-in details</b></summary>
<br>

The portal is an OAuth 2.1 authorization server. Assistants find everything on their own from
the 401:

- protected resource metadata at `/.well-known/oauth-protected-resource/mcp/citizen` (and `/officer`)
- server metadata at `/.well-known/oauth-authorization-server`
- dynamic registration, or a client metadata URL as the client id
- authorization code with PKCE; the `resource` you ask for becomes the token's audience
- a sign-in lasts 2 hours for a citizen and 8 for an officer, no matter how often it refreshes
- every token carries its sign-in id, so ending a sign-in stops it at once

</details>
