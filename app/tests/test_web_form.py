# -*- coding: utf-8 -*-
"""The citizen web form, end to end, after the rule changes."""
import io
import unittest

import app as portal
from tests.helpers import valid_form, cleanup

MOBILE = "5000000060"
PDF = b"%PDF-1.4 test document"


class WebForm(unittest.TestCase):
    def setUp(self):
        cleanup()
        self.valid_mobile = portal.valid_mobile
        portal.valid_mobile = lambda m: m == MOBILE or self.valid_mobile(m)
        self.c = portal.app.test_client()

    def tearDown(self):
        portal.valid_mobile = self.valid_mobile
        cleanup()

    def start(self):
        c = self.c
        c.get("/apply")
        with c.session_transaction() as s:
            answer = s["captcha_answer"]
        c.post("/apply", data={"mobile": MOBILE, "captcha": str(answer)})
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("SELECT code FROM otps WHERE mobile = %s ORDER BY id DESC LIMIT 1", (MOBILE,))
        code = cur.fetchone()[0]; cur.close(); conn.close()
        r = c.post("/verify", data={"otp": code})
        self.assertIn("/form/1", r.headers["Location"])

    def fill(self, **over):
        c = self.c
        data = valid_form(**over)
        c.post("/form/1", data={k: data[k] for k in
                                ("applicant_name", "dob", "gender", "marital_status", "husband_name")})
        c.post("/form/2", data={"village": data["village"], "block": data["block"]})
        c.post("/form/3", data={"bank_account": data["bank_account"], "ifsc": data["ifsc"]})
        c.post("/upload", data={"document": (io.BytesIO(PDF), "aadhaar.pdf")},
               content_type="multipart/form-data")

    def test_full_application(self):
        self.start()
        self.fill()
        r = self.c.post("/declaration")
        self.assertIn(b"SSP", r.data)
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("SELECT status, channel, block FROM applications WHERE mobile = %s", (MOBILE,))
        self.assertEqual(cur.fetchone(), ("PENDING", "portal", "Sonari"))
        cur.close(); conn.close()

    def test_defunct_ifsc_is_shown_before_submitting(self):
        self.start()
        self.fill(ifsc="UTBI0PUR281")
        r = self.c.get("/declaration")
        self.assertIn(b"no longer works", r.data)
        self.c.post("/declaration")
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("SELECT count(*) FROM applications WHERE mobile = %s", (MOBILE,))
        self.assertEqual(cur.fetchone()[0], 0)
        cur.close(); conn.close()


if __name__ == "__main__":
    unittest.main()
