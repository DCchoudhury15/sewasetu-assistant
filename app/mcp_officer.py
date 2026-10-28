# -*- coding: utf-8 -*-
"""
Officer MCP server: an assistant for the block officer who decides applications.

    uvicorn mcp_officer:app --host 0.0.0.0 --port 8002

The officer signs in on the portal with her own login; the assistant then works
only in her blocks (and only in the pilot blocks), shows what is waiting in the
order the law's clock runs out, does the routine checks on a case for her, and
records her decision through the portal's own decide_application(): one case at a
time, a reason for every rejection, her username on every decision. It cannot
edit an applicant's details, decide in bulk, or decide outside her blocks.
"""

import base64
import os
import re
from datetime import timedelta
from typing import Annotated, Literal

from pydantic import Field
from mcp.server.fastmcp import FastMCP
from mcp.types import (BlobResourceContents, EmbeddedResource, ImageContent, TextContent,
                       ToolAnnotations)

import app as portal
import oauth
from mcp_common import (PILOT_BLOCKS, PortalTokenVerifier, auth_settings, caller, client_name,
                        db, resource_url, transport_security, with_exact_metadata, STATUS_WORDS)

PATH = "/mcp/officer"

INSTRUCTIONS = """\
You are assisting a block officer of the Department of Social Welfare, Purvanchal,
who approves or rejects Old Age Pension applications. The decision is hers.

- Start with my_queue: oldest first, because an application nobody decides within
  15 days is approved automatically by law.
- Before any decision, open the case with get_case and look at the age proof with
  view_age_proof. Tell the officer what the checks found, plainly, including
  anything that does not match.
- Call decide only after the officer has told you her decision for that one case.
  A rejection needs a reason code (get_case lists them) and, for OTHER, a note.
  Never decide several cases from one instruction such as "approve all".
- Do not reveal applicants' bank details or mobile numbers beyond what the officer
  needs for the case in front of her.
"""

mcp = FastMCP(
    name="Sewa Setu officer assistant",
    instructions=INSTRUCTIONS,
    host="0.0.0.0",
    streamable_http_path=PATH,
    token_verifier=PortalTokenVerifier(resource_url(PATH), "officer"),
    auth=auth_settings(PATH, "officer"),
    transport_security=transport_security(),
    stateless_http=True,
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


class NotAllowed(Exception):
    pass


def current_officer():
    """The signed-in officer, limited to the pilot blocks."""
    username, _ = caller()
    officer = portal.load_officer(username)
    if not officer:
        raise NotAllowed("This officer account is not active. Sign in again.")
    officer.pop("password_hash", None)
    officer["blocks"] = [b for b in officer["blocks"] if b in PILOT_BLOCKS]
    if not officer["blocks"]:
        raise NotAllowed("None of your blocks is in the assistant pilot (%s). Use the "
                         "portal's admin pages." % ", ".join(PILOT_BLOCKS))
    return officer


def channel_words(channel):
    if channel == "assistant":
        return "assistant"
    return "portal or counter"


def deadline(submitted_at):
    return submitted_at + timedelta(days=portal.SLA_DAYS)


def days_left(submitted_at):
    return (deadline(submitted_at).date() - portal.now_ist().date()).days


# ---------------------------------------------------------------------------
# queue
# ---------------------------------------------------------------------------

def _queue(officer, block, limit):
    blocks = officer["blocks"]
    if block:
        if block not in officer["blocks"]:
            return {"error": "%s is not one of your blocks in the pilot: %s"
                             % (block, ", ".join(officer["blocks"]))}
        blocks = [block]
    conn = portal.get_db()
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM applications WHERE status = 'PENDING' AND block = ANY(%s)",
                (blocks,))
    total = cur.fetchone()[0]
    cur.execute("SELECT application_no, applicant_name, block, village, submitted_at, channel, "
                "doc_path FROM applications WHERE status = 'PENDING' AND block = ANY(%s) "
                "ORDER BY submitted_at ASC LIMIT %s", (blocks, limit))
    cases = []
    for no, name, blk, village, submitted, channel, doc in cur.fetchall():
        left = days_left(submitted)
        if left < 0:
            urgency = "overdue: approved automatically tonight"
        elif left == 0:
            urgency = "last day"
        else:
            urgency = "due in %d days" % left
        cases.append({
            "application_no": no, "applicant_name": name, "block": blk, "village": village,
            "submitted_on": submitted.strftime("%d %b %Y"),
            "days_left": left,
            "urgency": urgency,
            "applied_through": channel_words(channel),
            "age_proof_on_file": bool(doc),
        })
    cur.close(); conn.close()
    return {"officer": officer["full_name"], "blocks": blocks, "pending_total": total,
            "showing": len(cases), "cases": cases,
            "note": "Oldest first. Open one with get_case." if cases else "Nothing is waiting."}


@mcp.tool(annotations=READ)
async def my_queue(
        block: Annotated[str, Field(description="one of your blocks; empty for all")] = "",
        limit: Annotated[int, Field(ge=1, le=50)] = 10) -> dict:
    """Pending applications waiting for your decision, the ones closest to automatic
    approval first."""
    try:
        officer = await db(current_officer)
    except NotAllowed as e:
        return {"error": str(e)}
    return await db(_queue, officer, block.strip(), limit)


def _summary(officer):
    conn = portal.get_db()
    cur = conn.cursor()
    out = {}
    for block in officer["blocks"]:
        cur.execute("SELECT status, count(*) FROM applications WHERE block = %s GROUP BY status",
                    (block,))
        counts = dict(cur.fetchall())
        cur.execute("SELECT submitted_at FROM applications WHERE block = %s AND status = 'PENDING'",
                    (block,))
        overdue = 0
        due_soon = 0
        for (submitted,) in cur.fetchall():
            left = days_left(submitted)
            if left < 0:
                overdue += 1
            elif left <= 3:
                due_soon += 1
        out[block] = {"pending": counts.get("PENDING", 0),
                      "overdue": overdue,
                      "due_within_3_days": due_soon,
                      "approved": counts.get("APPROVED", 0),
                      "deemed_approved": counts.get("DEEMED_APPROVED", 0),
                      "rejected": counts.get("REJECTED", 0),
                      "withdrawn": counts.get("WITHDRAWN", 0)}
    cur.close(); conn.close()
    return {"officer": officer["full_name"], "by_block": out}


@mcp.tool(annotations=READ)
async def queue_summary() -> dict:
    """Counts for your blocks: pending, overdue, due soon, and decided so far."""
    try:
        officer = await db(current_officer)
    except NotAllowed as e:
        return {"error": str(e)}
    return await db(_summary, officer)


# ---------------------------------------------------------------------------
# one case
# ---------------------------------------------------------------------------

CASE_COLUMNS = ("id, application_no, applicant_name, mobile, dob, gender, marital_status, "
                "husband_name, village, block, bank_account, ifsc, doc_path, status, "
                "submitted_at, decided_at, decided_by, channel")


def _load_case(cur, officer, application_no):
    cur.execute("SELECT " + CASE_COLUMNS + " FROM applications WHERE application_no = %s",
                ((application_no or "").strip().upper(),))
    row = cur.fetchone()
    if not row:
        raise NotAllowed("No application %s." % application_no)
    names = [c.strip() for c in CASE_COLUMNS.split(",")]
    case = dict(zip(names, row))
    if case["block"] not in officer["blocks"]:
        raise NotAllowed("Application %s is in %s block, which is not one of your blocks in the "
                         "pilot." % (case["application_no"], case["block"]))
    return case


def _checks(cur, case):
    """The routine checks an officer does on a case, done for her. Each says what was
    checked and what was found."""
    checks = []
    dob, submitted = case["dob"], case["submitted_at"]
    if dob and submitted:
        at_sub = portal.age_on(dob, submitted.date())
        checks.append({"check": "age %d or above on the day of applying" % portal.MIN_AGE,
                       "ok": at_sub >= portal.MIN_AGE,
                       "found": "%d on %s" % (at_sub, submitted.strftime("%d %b %Y"))})
    doc = case["doc_path"]
    if not doc:
        on_file, found = False, "no document on file"
    elif not os.path.exists(doc):
        on_file, found = False, "document missing from storage"
    else:
        on_file, found = True, "yes, use view_age_proof to read it"
    checks.append({"check": "age proof on file", "ok": on_file, "found": found})
    ifsc = case["ifsc"] or ""
    ifsc_problem = ""
    if not ifsc:
        ifsc_problem = "no IFSC"
    elif not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
        ifsc_problem = "%s is not a valid 11-character IFSC" % ifsc
    elif ifsc[:4] in portal.DEFUNCT_IFSC_PREFIXES:
        ifsc_problem = "%s is an old %s code; DBT payments to it bounce" % (
            ifsc, portal.DEFUNCT_IFSC_PREFIXES[ifsc[:4]])
    checks.append({"check": "IFSC can receive DBT", "ok": not ifsc_problem,
                   "found": ifsc_problem or ifsc})
    cur.execute("SELECT application_no, applicant_name, status, block FROM applications "
                "WHERE bank_account = %s AND id <> %s AND status IN %s",
                (case["bank_account"], case["id"], portal.ACTIVE_STATUSES))
    same_account = cur.fetchall()
    account_check = {"check": "bank account not used by another live pension",
                     "ok": True, "found": "not used elsewhere"}
    if same_account:
        uses = ["%s (%s, %s, %s)" % r for r in same_account]
        account_check["ok"] = False
        account_check["found"] = "; ".join(uses)
        account_check["note"] = "a husband and wife may share a joint account; ask if unsure"
    checks.append(account_check)
    cur.execute("SELECT application_no, status, block FROM applications WHERE "
                "lower(applicant_name) = lower(%s) AND dob = %s AND id <> %s AND status IN %s",
                (case["applicant_name"], dob, case["id"], portal.ACTIVE_STATUSES))
    same_person = cur.fetchall()
    person_check = {"check": "same name and date of birth not already a pensioner",
                    "ok": True, "found": "no match"}
    if same_person:
        person_check["ok"] = False
        person_check["found"] = "; ".join("%s (%s, %s)" % r for r in same_person)
    checks.append(person_check)
    if case["status"] in ("APPROVED", "DEEMED_APPROVED") and dob and submitted and \
            portal.age_on(dob, submitted.date()) < portal.MIN_AGE:
        checks.append({"check": "approved while under %d" % portal.MIN_AGE, "ok": False,
                       "found": "this pension was granted before the applicant turned %d; "
                                "refer to the department (no automatic change is made)"
                                % portal.MIN_AGE})
    return checks


def _case(officer, application_no):
    conn = portal.get_db()
    cur = conn.cursor()
    try:
        case = _load_case(cur, officer, application_no)
        checks = _checks(cur, case)
        cur.execute("SELECT at, action, actor, note FROM audit_log WHERE application_id = %s "
                    "ORDER BY at ASC", (case["id"],))
        history = []
        for at, action, actor, note in cur.fetchall():
            history.append({"when": at.strftime("%d %b %Y %H:%M"), "what": action, "by": actor,
                            "note": note or ""})
    finally:
        cur.close(); conn.close()
    dob = case["dob"]
    out = {
        "application_no": case["application_no"], "status": case["status"],
        "status_in_words": STATUS_WORDS.get(case["status"], case["status"]),
        "applicant": {
            "name": case["applicant_name"],
            "date_of_birth": dob.strftime("%d/%m/%Y") if dob else None,
            "age_today": portal.age_on(dob, portal.now_ist().date()) if dob else None,
            "gender": case["gender"], "marital_status": case["marital_status"],
            "late_husband_name": case["husband_name"] or None,
            "village": case["village"], "block": case["block"], "mobile": case["mobile"],
            "bank_account": case["bank_account"], "ifsc": case["ifsc"]},
        "submitted_on": case["submitted_at"].strftime("%d %b %Y %H:%M") if case["submitted_at"] else None,
        "applied_through": channel_words(case["channel"]),
        "checks": checks,
        "all_checks_ok": all(c["ok"] for c in checks),
        "history": history,
    }
    if case["status"] == "PENDING":
        left = days_left(case["submitted_at"])
        out["decide_by"] = deadline(case["submitted_at"]).strftime("%d %b %Y")
        out["days_left"] = left
        out["reject_reasons"] = portal.REJECT_REASONS
    else:
        decided_on = "-"
        if case["decided_at"]:
            decided_on = case["decided_at"].strftime("%d %b %Y")
        out["decided"] = "%s by %s" % (decided_on, case["decided_by"] or "-")
    return out


@mcp.tool(annotations=READ)
async def get_case(application_no: str) -> dict:
    """One application in full, with the routine checks done (age on the day of applying,
    age proof on file, IFSC, bank account or person already a pensioner) and its history."""
    try:
        officer = await db(current_officer)
        return await db(_case, officer, application_no)
    except NotAllowed as e:
        return {"error": str(e)}


def _document(officer, application_no):
    conn = portal.get_db()
    cur = conn.cursor()
    try:
        case = _load_case(cur, officer, application_no)
    finally:
        cur.close(); conn.close()
    path = case["doc_path"]
    if not path or not os.path.exists(path):
        return None, "No age proof on file for %s." % case["application_no"], case
    with open(path, "rb") as fh:
        return fh.read(), path, case


@mcp.tool(annotations=READ)
async def view_age_proof(application_no: str) -> list:
    """The age-proof document of an application (image or PDF), to compare with the name
    and date of birth in the application."""
    try:
        officer = await db(current_officer)
        data, path, case = await db(_document, officer, application_no)
    except NotAllowed as e:
        return [TextContent(type="text", text=str(e))]
    if data is None:
        return [TextContent(type="text", text=path)]
    dob = "-"
    if case["dob"]:
        dob = case["dob"].strftime("%d/%m/%Y")
    text = TextContent(type="text", text="Age proof for %s: compare with name %s and date of "
                       "birth %s." % (case["application_no"], case["applicant_name"], dob))
    ext = path.rsplit(".", 1)[-1].lower()
    blob = base64.b64encode(data).decode()
    if ext == "pdf":
        return [text, EmbeddedResource(type="resource", resource=BlobResourceContents(
            uri="sewasetu://age-proof/%s.pdf" % case["application_no"], mimeType="application/pdf",
            blob=blob))]
    mime = "image/png" if ext == "png" else "image/jpeg"
    return [text, ImageContent(type="image", data=blob, mimeType=mime)]


# ---------------------------------------------------------------------------
# decision
# ---------------------------------------------------------------------------

def _decide(officer, application_no, decision, reason_code, note, via):
    conn = portal.get_db()
    cur = conn.cursor()
    try:
        case = _load_case(cur, officer, application_no)
    except NotAllowed as e:
        cur.close(); conn.close()
        return {"saved": False, "message": str(e)}
    ok, message = portal.decide_application(cur, case["id"], officer, decision, reason_code,
                                            note, channel_note="via assistant: %s" % via)
    if ok:
        conn.commit()
    else:
        conn.rollback()
    cur.close(); conn.close()
    out = {"saved": ok, "message": message if ok else "Not saved: " + message}
    if ok:
        out["recorded_against"] = "%s (%s)" % (officer["full_name"], officer["username"])
    return out


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                      idempotentHint=False, openWorldHint=False))
async def decide(
        application_no: str,
        decision: Literal["approve", "reject"],
        officer_confirmed: Annotated[bool, Field(
            description="true only after the officer has told you her decision for THIS case")],
        reason_code: Annotated[str, Field(
            description="required to reject: one of the reject_reasons from get_case")] = "",
        note: Annotated[str, Field(description="the officer's note; required for reason OTHER")] = "",
) -> dict:
    """Record the officer's decision on one pending application, against her name. The
    applicant is told by SMS. Cannot be undone from here."""
    if not officer_confirmed:
        return {"saved": False, "message": "Ask the officer for her decision on %s first."
                % application_no}
    try:
        officer = await db(current_officer)
    except NotAllowed as e:
        return {"saved": False, "message": str(e)}
    _, claims = caller()
    via = await db(client_name, claims.get("client_id"))
    if decision == "approve":
        status = "APPROVED"
    else:
        status = "REJECTED"
    return await db(_decide, officer, application_no, status, reason_code, note, via)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                      idempotentHint=True, openWorldHint=False))
async def sign_out() -> dict:
    """End this sign-in now."""
    _, claims = caller()
    await db(oauth.end_signins, [claims.get("sid")])
    return {"signed_out": True}


app = with_exact_metadata(mcp.streamable_http_app(), PATH, "officer",
                          "Sewa Setu: block officer's queue and decisions")
