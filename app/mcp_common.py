# -*- coding: utf-8 -*-
"""
Shared pieces of the two MCP servers (citizen and officer).

Both servers are resource servers for the portal's own OAuth: a person signs in on
the portal (citizen by OTP, officer by login), the assistant gets a token whose
audience is the server's URL, and every call is checked with oauth.verify_access()
(signature, issuer, audience, expiry, and that the sign-in has not been ended).

The servers import the portal's rule functions (validate_application,
create_application, decide_application ...) and use the same database, so the
portal stays the system of record and no rule is written twice.
"""

import os
from urllib.parse import urlparse

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings

import app as portal
import oauth

BASE_URL = oauth.ISSUER

# Blocks where applying through an assistant is open (the pilot). Elsewhere the
# assistant explains and sends the person to the counter or the website.
PILOT_BLOCKS = []
for _name in os.environ.get("AGENT_PILOT_BLOCKS", "Sonari,Rajapara,Namti").split(","):
    if _name.strip() in portal.BLOCKS:
        PILOT_BLOCKS.append(_name.strip())


def resource_url(path):
    return BASE_URL + path


class PortalTokenVerifier:
    """Accept only live portal tokens issued for this server with the right role."""

    def __init__(self, audience, role):
        self.audience = audience
        self.role = role

    async def verify_token(self, token):
        claims = await anyio.to_thread.run_sync(oauth.verify_access, token, self.audience)
        if not claims or claims.get("role") != self.role:
            return None
        return AccessToken(token=token, client_id=claims.get("client_id", ""),
                           scopes=(claims.get("scope") or "").split(),
                           expires_at=claims.get("exp"), resource=self.audience,
                           subject=claims.get("sub"), claims=claims)


def auth_settings(path, scope):
    return AuthSettings(issuer_url=BASE_URL, resource_server_url=resource_url(path),
                        required_scopes=[scope], validate_token_resource=False,
                        service_documentation_url=BASE_URL + "/about")


def transport_security():
    # Refuse requests whose Host header is not ours (DNS rebinding).
    host = urlparse(BASE_URL).netloc
    hosts = [host, host.split(":")[0], host.split(":")[0] + ":*"]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                     allowed_hosts=hosts,
                                     allowed_origins=[BASE_URL])


def caller():
    """(subject id, claims) of the person the current request acts for."""
    claims = get_access_token().claims or {}
    subject = claims.get("sub") or ""      # "citizen:<mobile>" or "officer:<username>"
    if ":" not in subject:
        return "", claims
    return subject.split(":", 1)[1], claims


def client_name(client_id):
    """The name the assistant registered with, for the audit trail."""
    conn = portal.get_db()
    cur = conn.cursor()
    cur.execute("SELECT client_name FROM oauth_clients WHERE client_id = %s", (client_id,))
    row = cur.fetchone()
    cur.close(); conn.close()
    if row:
        return row[0][:60]
    return (client_id or "unknown")[:60]


async def db(fn, *args):
    """Run blocking database code off the event loop."""
    return await anyio.to_thread.run_sync(fn, *args)


STATUS_WORDS = {
    "PENDING": "waiting for the block officer's decision",
    "APPROVED": "approved",
    "DEEMED_APPROVED": "approved automatically because it was not decided within %d days"
                       % portal.SLA_DAYS,
    "REJECTED": "rejected",
    "WITHDRAWN": "withdrawn by the applicant",
}


def mask_account(number):
    """Show only the last four digits of a bank account."""
    number = number or ""
    if len(number) <= 4:
        return number
    return "X" * (len(number) - 4) + number[-4:]


def with_exact_metadata(starlette_app, path, scope, name):
    """Serve the protected-resource metadata (RFC 9728) ourselves, ahead of the SDK's
    route. The SDK writes the issuer as a URL object, which adds a trailing slash
    ("https://host/"), while the portal's issuer and its tokens say "https://host";
    clients that compare issuers exactly would refuse to sign in."""
    body = {"resource": resource_url(path), "authorization_servers": [BASE_URL],
            "scopes_supported": [scope], "bearer_methods_supported": ["header"],
            "resource_name": name, "resource_documentation": BASE_URL + "/about"}

    async def metadata(request):
        return JSONResponse(body, headers={"Access-Control-Allow-Origin": "*"})

    starlette_app.router.routes.insert(
        0, Route("/.well-known/oauth-protected-resource" + path, metadata, methods=["GET"]))
    return starlette_app
