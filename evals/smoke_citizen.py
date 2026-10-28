# -*- coding: utf-8 -*-
"""Call every citizen tool once through a real MCP client session.

    python evals/smoke_citizen.py http://localhost:8100 9876500001
"""

import asyncio
import base64
import json
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from signin import sign_in

PDF = base64.b64encode(b"%PDF-1.4\n% age proof for testing\n").decode()


async def main(base, mobile):
    url = base + "/mcp/citizen"
    tok = sign_in(url, mobile=mobile)
    headers = {"Authorization": "Bearer " + tok["access_token"]}
    async with streamablehttp_client(url, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            init = await s.initialize()
            print("server:", init.serverInfo.name)
            tools = await s.list_tools()
            print("tools:", [t.name for t in tools.tools])

            async def call(name, **args):
                r = await s.call_tool(name, args)
                if r.isError:
                    print("\n>>", name, "TOOL ERROR:", r.content[0].text[:800]); return {}
                out = r.structuredContent or json.loads(r.content[0].text)
                print("\n>>", name, json.dumps(args)[:120], "\n", json.dumps(out, indent=1)[:900])
                return out

            await call("scheme_info")
            await call("find_block", village="lakhipur")
            await call("check_eligibility", date_of_birth="12/03/1968", block="Sonari")
            doc = await call("upload_age_proof", file_name="aadhaar.pdf", file_base64=PDF)
            bad = await call("preview_application", applicant_name="Smoke Tester " + mobile[-4:],
                             date_of_birth="1954-08-15", gender="female", marital_status="widowed",
                             village="Lakhipur", block="Sonari", bank_account="3012 4455 6677",
                             ifsc="UTBI0PUR281", document_id=doc["document_id"])
            good = await call("preview_application", applicant_name="Smoke Tester " + mobile[-4:],
                              date_of_birth="15/08/1954", gender="Female", marital_status="Widowed",
                              village="Lakhipur", block="Sonari", bank_account="301244556677",
                              ifsc="SBIN0003077", document_id=doc["document_id"])
            await call("submit_application", confirmation_id=good["confirmation_id"],
                       applicant_agrees_to_declaration=False)
            sub = await call("submit_application", confirmation_id=good["confirmation_id"],
                             applicant_agrees_to_declaration=True)
            again = await call("submit_application", confirmation_id=good["confirmation_id"],
                               applicant_agrees_to_declaration=True)
            assert again["application_no"] == sub["application_no"]
            await call("my_application")
            await call("withdraw_application", application_no=sub["application_no"],
                       applicant_confirms=True)
            await call("sign_out")
    # the same access token must now be refused
    import httpx
    r = httpx.post(url, headers=dict(headers, Accept="application/json, text/event-stream"),
                   json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    print("\nafter sign_out the old token gets HTTP", r.status_code)
    assert r.status_code == 401


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
