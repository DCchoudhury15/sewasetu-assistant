# -*- coding: utf-8 -*-
"""
Sign in to a Sewa Setu MCP server the way an assistant does, without a browser:
discovery from the server's 401, client registration, authorization with PKCE,
the portal's own sign-in page (citizen: OTP read from the simulated SMS gateway;
officer: username and password), consent, and the token exchange.

Used by the eval runner and the smoke test. Talks only to public URLs.
"""

import base64
import hashlib
import re
import secrets
import time
from urllib.parse import urlparse, parse_qs

import httpx

REDIRECT = "http://localhost:53682/callback"


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def read_otp(base, mobile, after_id=0, timeout=20):
    """Wait for the OTP SMS to be 'delivered' by the simulated gateway."""
    end = time.time() + timeout
    while time.time() < end:
        msgs = httpx.get(base + "/__gateway/api/messages", params={"to": mobile}).json()["messages"]
        for m in reversed(msgs):
            if m["id"] > after_id and m["delivered"] and "OTP" in (m["text"] or ""):
                return re.search(r"\b(\d{6})\b", m["text"]).group(1)
        time.sleep(1)
    raise RuntimeError("no OTP delivered to %s" % mobile)


def last_sms_id(base, mobile):
    msgs = httpx.get(base + "/__gateway/api/messages", params={"to": mobile}).json()["messages"]
    return max([m["id"] for m in msgs] or [0])


def sign_in(mcp_url, mobile=None, username=None, password=None, client_name="Eval assistant"):
    """Returns the token response (access_token, refresh_token, ...)."""
    with httpx.Client(follow_redirects=False, timeout=30) as c:
        r = c.post(mcp_url, json={})
        assert r.status_code == 401, r.status_code
        prm_url = re.search(r'resource_metadata="([^"]+)"', r.headers["www-authenticate"]).group(1)
        prm = c.get(prm_url).json()
        issuer = prm["authorization_servers"][0]
        asm = c.get(issuer + "/.well-known/oauth-authorization-server").json()
        assert asm["issuer"] == issuer
        reg = c.post(asm["registration_endpoint"], json={
            "client_name": client_name, "redirect_uris": [REDIRECT]}).json()
        verifier, challenge = _pkce()
        r = c.get(asm["authorization_endpoint"], params={
            "client_id": reg["client_id"], "redirect_uri": REDIRECT, "response_type": "code",
            "scope": prm["scopes_supported"][0], "resource": prm["resource"],
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "x"})
        login = issuer + r.headers["location"] if r.headers["location"].startswith("/") else r.headers["location"]
        if mobile:
            before = last_sms_id(issuer, mobile)
            r = c.post(login, data={"mobile": mobile})
            otp = read_otp(issuer, mobile, before)
            r = c.post(login, data={"otp": otp})
        else:
            r = c.post(login, data={"username": username, "password": password})
        assert r.status_code == 302, "sign-in refused: %s" % r.text[:300]
        consent = issuer + r.headers["location"] if r.headers["location"].startswith("/") else r.headers["location"]
        r = c.post(consent, data={"decision": "allow"})
        code = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
        tok = c.post(asm["token_endpoint"], data={
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "client_id": reg["client_id"], "redirect_uri": REDIRECT, "resource": prm["resource"]})
        tok.raise_for_status()
        return tok.json()
