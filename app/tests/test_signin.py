# -*- coding: utf-8 -*-
"""The OAuth sign-in an assistant goes through, end to end, with the Flask test client."""
import base64
import hashlib
import re
import secrets
import unittest
from urllib.parse import urlparse, parse_qs

import app as portal
import oauth
from tests.helpers import cleanup

MOBILE = "5000000040"
RESOURCE = "https://example.test/mcp/citizen"
REDIRECT = "http://localhost:33418/callback"


def latest_otp():
    conn = portal.get_db(); cur = conn.cursor()
    cur.execute("SELECT code FROM otps WHERE mobile = %s ORDER BY id DESC LIMIT 1", (MOBILE,))
    code = cur.fetchone()[0]
    cur.close(); conn.close()
    return code


class CitizenSignIn(unittest.TestCase):
    def setUp(self):
        cleanup()
        self.valid_mobile = portal.valid_mobile
        portal.valid_mobile = lambda m: m == MOBILE or self.valid_mobile(m)
        self.client = portal.app.test_client()

    def tearDown(self):
        portal.valid_mobile = self.valid_mobile
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM oauth_refresh_tokens WHERE subject = %s", ("citizen:" + MOBILE,))
        cur.execute("DELETE FROM oauth_sessions WHERE subject = %s", ("citizen:" + MOBILE,))
        conn.commit(); cur.close(); conn.close()
        cleanup()

    def sign_in(self):
        c = self.client
        reg = c.post("/oauth/register", json={"client_name": "Test assistant",
                                               "redirect_uris": [REDIRECT]}).get_json()
        verifier = secrets.token_urlsafe(40)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        r = c.get("/oauth/authorize", query_string={
            "client_id": reg["client_id"], "redirect_uri": REDIRECT, "response_type": "code",
            "code_challenge": challenge, "code_challenge_method": "S256", "scope": "citizen",
            "resource": RESOURCE, "state": "s1"})
        login = r.headers["Location"]
        c.post(login, data={"mobile": MOBILE})
        r = c.post(login, data={"otp": latest_otp()})
        consent = r.headers["Location"]
        r = c.post(consent, data={"decision": "allow"})
        code = parse_qs(urlparse(r.headers["Location"]).query)["code"][0]
        tok = c.post("/oauth/token", data={
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "client_id": reg["client_id"], "redirect_uri": REDIRECT, "resource": RESOURCE})
        return reg["client_id"], tok.get_json()

    def test_sign_in_gives_a_live_token_for_this_resource_only(self):
        _, tok = self.sign_in()
        claims = oauth.verify_access(tok["access_token"], RESOURCE)
        self.assertEqual(claims["sub"], "citizen:" + MOBILE)
        self.assertIsNone(oauth.verify_access(tok["access_token"], "https://example.test/mcp/officer"))

    def test_signing_out_stops_the_access_token_at_once(self):
        client_id, tok = self.sign_in()
        self.client.post("/oauth/revoke", data={"token": tok["refresh_token"], "client_id": client_id})
        self.assertIsNone(oauth.verify_access(tok["access_token"], RESOURCE))
        r = self.client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                                   "refresh_token": tok["refresh_token"]})
        self.assertEqual(r.status_code, 400)

    def test_revoking_the_access_token_ends_the_sign_in(self):
        client_id, tok = self.sign_in()
        self.client.post("/oauth/revoke", data={"token": tok["access_token"], "client_id": client_id})
        self.assertIsNone(oauth.verify_access(tok["access_token"], RESOURCE))

    def test_refresh_keeps_the_same_sign_in(self):
        client_id, tok = self.sign_in()
        new = self.client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                                     "refresh_token": tok["refresh_token"]}).get_json()
        old_claims = oauth.verify_access(tok["access_token"], RESOURCE)
        new_claims = oauth.verify_access(new["access_token"], RESOURCE)
        self.assertEqual(old_claims["sid"], new_claims["sid"])
        self.assertEqual(old_claims["session_ends"], new_claims["session_ends"])


if __name__ == "__main__":
    unittest.main()
