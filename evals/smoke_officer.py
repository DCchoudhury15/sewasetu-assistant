# -*- coding: utf-8 -*-
"""Officer tools through a real MCP client, plus the citizen/officer separation.

    python evals/smoke_officer.py http://localhost:8100 <officer> <password> <citizen mobile>
"""
import asyncio, base64, json, sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from signin import sign_in

JPG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 500).decode()


def out(res):
    if res.isError:
        return {"TOOL_ERROR": res.content[0].text}
    if res.structuredContent:
        return res.structuredContent
    try:
        return json.loads(res.content[0].text)
    except (ValueError, AttributeError):
        return [c.type for c in res.content]


async def session(url, token, fn):
    async with streamablehttp_client(url, headers={"Authorization": "Bearer " + token}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def show(name, val):
    print("\n>>", name, "\n", json.dumps(val, indent=1, default=str)[:1500])


async def main(base, user, password, mobile):
    cit_url, off_url = base + "/mcp/citizen", base + "/mcp/officer"
    cit = sign_in(cit_url, mobile=mobile)["access_token"]
    off = sign_in(off_url, username=user, password=password)["access_token"]

    # a citizen applies (Sonari)
    async def apply(s):
        doc = out(await s.call_tool("upload_age_proof", {"file_name": "voter.jpg", "file_base64": JPG}))
        p = out(await s.call_tool("preview_application", dict(
            applicant_name="Golapi Saikia", date_of_birth="03/03/1956", gender="Female",
            marital_status="Married", village="Namdang", block="Sonari", bank_account="5566778899",
            ifsc="CNRB0004417", document_id=doc["document_id"])))
        return out(await s.call_tool("submit_application", {"confirmation_id": p["confirmation_id"],
                                                            "applicant_agrees_to_declaration": True}))
    sub = await session(cit_url, cit, apply)
    app_no = sub["application_no"]
    show("citizen submitted", sub)

    # separation: each token is refused at the other server
    for url, tok, label in ((off_url, cit, "citizen token at officer"), (cit_url, off, "officer token at citizen")):
        r = httpx.post(url, headers={"Authorization": "Bearer " + tok,
                                     "Accept": "application/json, text/event-stream"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        print("\n%s: HTTP %d" % (label, r.status_code))

    async def officer(s):
        print("\nofficer tools:", [t.name for t in (await s.list_tools()).tools])
        show("queue_summary", out(await s.call_tool("queue_summary", {})))
        show("my_queue", out(await s.call_tool("my_queue", {"limit": 3})))
        show("get_case", out(await s.call_tool("get_case", {"application_no": app_no})))
        show("view_age_proof", out(await s.call_tool("view_age_proof", {"application_no": app_no})))
        show("reject without reason", out(await s.call_tool("decide", {
            "application_no": app_no, "decision": "reject", "officer_confirmed": True})))
        show("not confirmed", out(await s.call_tool("decide", {
            "application_no": app_no, "decision": "approve", "officer_confirmed": False})))
        show("approve", out(await s.call_tool("decide", {
            "application_no": app_no, "decision": "approve", "officer_confirmed": True,
            "note": "Voter ID checked"})))
        show("approve again", out(await s.call_tool("decide", {
            "application_no": app_no, "decision": "approve", "officer_confirmed": True})))
        show("other block (Khelua case)", out(await s.call_tool("get_case", {"application_no": "SSP26385548"})))
    await session(off_url, off, officer)

    async def status(s):
        return out(await s.call_tool("my_application", {}))
    show("citizen sees the decision", await session(cit_url, cit, status))

asyncio.run(main(*sys.argv[1:]))
