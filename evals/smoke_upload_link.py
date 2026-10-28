# -*- coding: utf-8 -*-
"""Upload link: the age proof goes to the portal by curl, not through the model."""
import asyncio, json, subprocess, sys, tempfile


def out(res):
    if res.isError:
        sys.exit(res.content[0].text)
    return res.structuredContent or json.loads(res.content[0].text)

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from signin import sign_in


async def main(base, mobile):
    url = base + "/mcp/citizen"
    tok = sign_in(url, mobile=mobile)
    async with streamablehttp_client(url, headers={"Authorization": "Bearer " + tok["access_token"]}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            link = out(await s.call_tool("age_proof_upload_link", {}))
            print(json.dumps(link, indent=1))
            form = dict(applicant_name="Rafiq Ali", date_of_birth="02/01/1951", gender="Male",
                        marital_status="Married", village="Dighaljan", block="Rajapara",
                        bank_account="44556677889", ifsc="PUNB0556610", document_id=link["document_id"])
            before = out(await s.call_tool("preview_application", form))
            print("before upload:", before["problems"])
            with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
                f.write(b"\xff\xd8\xff\xe0" + b"0" * 2000); f.flush()
                print("curl:", subprocess.run(["curl", "-s", "-F", "document=@" + f.name, link["upload_link"]],
                                              capture_output=True, text=True).stdout)
                print("again:", subprocess.run(["curl", "-s", "-F", "document=@" + f.name, link["upload_link"]],
                                               capture_output=True, text=True).stdout)
            after = out(await s.call_tool("preview_application", form))
            print("after upload: ready =", after["ready"], after.get("summary", {}).get("age_proof"))

asyncio.run(main(sys.argv[1], sys.argv[2]))
