# Design note: Sewa Setu, agent-ready

For the Director, Department of Social Welfare, Purvanchal.

## What was built

Two MCP servers on the portal: `/mcp/citizen` lets any assistant help a person apply
for the Old Age Pension and follow it up; `/mcp/officer` helps a block officer see her
queue, check a case and record her decision. Both sign people in through the portal's
own OAuth (OTP for citizens, login for officers), work only in the pilot blocks
(Sonari, Rajapara, Namti), and write to the same database as the web form. Fourteen
invented people were played against them through Claude Code on a small model; the
results and what they changed are at `/eval-dashboard`.

The scheme window in `config/app.ini` closed on 31 October 2026, the same night this was
due, while testing runs through November. The window is now a setting (`SCHEME_DEADLINE`),
and the deployment extends it to 30 November 2026 the way a department notification would;
the assistant enforces whatever date is set, on the portal's IST clock.

## The three decisions that mattered most

**1. The assistant is another counter, not a new system.** The MCP servers have no
rules of their own: they call the portal's `validate_application`,
`create_application` and `decide_application`, so an assistant cannot admit anyone the
web form would refuse, and every application is visible in both places. Applying is
two calls on purpose: `preview_application` returns every problem in plain words (or a
summary), and `submit_application` submits exactly what was previewed, only with the
applicant's own yes to the declaration, and gives the same answer if retried. Rules
the form "naturally should have" were added once, in the shared function: IFSC
required and dead merged-bank codes refused, one live pension per person across
mobile numbers (the evals created exactly that double pension before the fix), a lock
so two submissions at once cannot both get in.

**2. Two servers, two kinds of people, one sign-in.** The citizen's assistant cannot
even list officer tools: separate endpoints, separate token audiences, a citizen token
is refused at the officer server and the other way round. The assistant never sees the
OTP or the password. Every tool acts only for the mobile or officer that signed in.
Because applicants share phones and sit at kiosks, signing out (from the assistant, the
status page, or the officer) now stops the token at once, not 20 minutes later. The
officer's assistant does the checks she would do (age on the day of applying, age
proof, IFSC, already a pensioner) and shows her the document, but cannot decide without
her confirmation for that one case, cannot decide in bulk or outside her blocks, and
needs a reason code to reject. Her username goes on every decision.

**3. Evals check the portal, not the conversation.** Each invented person has who is
typing, how they talk, what they know, and the SQL that must hold at the end. A second
model plays the person; the assistant is the same kind of client the assessors use. A
persona passes only if the database is right. This found real problems: the assistant
tried a made-up birth date in a check, twice missed the age proof sitting in its own
folder, and kept asking for a mobile number it could not see. Each became a change
(logged on the dashboard). The last full run passed 13 of 14; the miss was a fault in
the test, fixed and re-run.

## What I would do differently with more time

**Verify age from the source instead of a photo.** Today the age proof is a photo:
the citizen uploads it through a one-time link (a phone photo is too large to pass
through a model), and the officer or her assistant reads it. That is the weakest link:
photos are blurry, easy to edit, and a small model can misread a date. With more time I
would fetch the verified date of birth through DigiLocker or Aadhaar e-KYC with the
applicant's consent, so the rule "60 or above" is checked against an issued record, not
a picture, and the upload step disappears for most people.

## Found in the data, for the department

- 532 pensions were approved for people who were 58 or 59 when they applied (all born
  Nov-Dec 1966): the old check looked only at the birth year. Flagged to officers, not
  changed automatically.
- 16,576 pensioners have IFSC `UTBI0PUR2819`: 12 characters, and a United Bank of India
  code that stopped working after the 2020 merger. DBT to these accounts would bounce.
- The session signing key was in the code (anyone could sign in as admin); OTPs could
  be guessed without limit; an upload name could write outside the upload folder. Fixed.
