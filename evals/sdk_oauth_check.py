# -*- coding: utf-8 -*-
"""
Sign in with the MCP SDK's own OAuth client (the same steps a desktop assistant
takes by itself: 401, discovery, client registration, PKCE, resource indicator,
token, refresh), then list the tools. Only the person's part (typing the mobile
and OTP, pressing Allow) is done here with plain HTTP.

    python evals/sdk_oauth_check.py http://localhost:8100 citizen 9123400001
    python evals/sdk_oauth_check.py http://localhost:8100 officer rina.hazarika <password>
"""

import asyncio
import sys
from urllib.parse import urlparse, parse_qs

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata

from signin import read_otp, last_sms_id

REDIRECT = "http://localhost:53999/callback"


class MemoryStorage(TokenStorage):
    def __init__(self):
        self.tokens = None
        self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, info):
        self.client = info


def person_signs_in(auth_url, base, role, who, password):
    """What the person does in the browser: sign in on the portal and press Allow."""
    with httpx.Client(follow_redirects=False, timeout=30) as c:
        r = c.get(auth_url)
        login = base + r.headers["location"]
        if role == "citizen":
            before = last_sms_id(base, who)
            c.post(login, data={"mobile": who})
            r = c.post(login, data={"otp": read_otp(base, who, before)})
        else:
            r = c.post(login, data={"username": who, "password": password})
        consent = base + r.headers["location"]
        r = c.post(consent, data={"decision": "allow"})
        return r.headers["location"]


async def main(base, role, who, password=""):
    url = base + "/mcp/" + role
    result = {}

    async def redirect_handler(auth_url):
        print("client opened:", auth_url.split("?")[0], "with",
              sorted(parse_qs(urlparse(auth_url).query)))
        result["callback"] = person_signs_in(auth_url, base, role, who, password)

    async def callback_handler():
        q = parse_qs(urlparse(result["callback"]).query)
        return q["code"][0], q.get("state", [None])[0]

    storage = MemoryStorage()
    auth = OAuthClientProvider(
        server_url=url,
        client_metadata=OAuthClientMetadata(client_name="SDK OAuth check", redirect_uris=[REDIRECT],
                                            grant_types=["authorization_code", "refresh_token"],
                                            response_types=["code"], token_endpoint_auth_method="none"),
        storage=storage, redirect_handler=redirect_handler, callback_handler=callback_handler)
    async with streamablehttp_client(url, auth=auth) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("signed in, tools:", [t.name for t in tools.tools])
    print("token scope:", storage.tokens.scope, "| has refresh token:", bool(storage.tokens.refresh_token))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
