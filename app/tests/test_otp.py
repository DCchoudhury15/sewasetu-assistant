# -*- coding: utf-8 -*-
import unittest
from datetime import timedelta

import app as portal
from tests.helpers import cleanup

MOBILE = "5000000020"


def latest_code():
    conn = portal.get_db(); cur = conn.cursor()
    cur.execute("SELECT code FROM otps WHERE mobile = %s ORDER BY id DESC LIMIT 1", (MOBILE,))
    code = cur.fetchone()[0]
    cur.close(); conn.close()
    return code


def wrong(code):
    return "%06d" % ((int(code) + 1) % 1000000)


class OneTimePasswords(unittest.TestCase):
    def setUp(self):
        cleanup()

    tearDown = setUp

    def test_code_works_once(self):
        self.assertIsNone(portal.issue_otp(MOBILE))
        code = latest_code()
        self.assertEqual(portal.check_otp(MOBILE, code), (True, ""))
        self.assertFalse(portal.check_otp(MOBILE, code)[0])

    def test_code_stops_after_five_wrong_tries(self):
        portal.issue_otp(MOBILE)
        code = latest_code()
        for _ in range(portal.OTP_MAX_TRIES):
            self.assertFalse(portal.check_otp(MOBILE, wrong(code))[0])
        ok, message = portal.check_otp(MOBILE, code)
        self.assertFalse(ok)
        self.assertIn("new OTP", message)

    def test_expired_code(self):
        portal.issue_otp(MOBILE)
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("UPDATE otps SET created_at = %s WHERE mobile = %s",
                    (portal.now_ist() - timedelta(seconds=portal.OTP_VALIDITY_SECONDS + 1), MOBILE))
        conn.commit(); cur.close(); conn.close()
        self.assertIn("expired", portal.check_otp(MOBILE, latest_code())[1])

    def test_send_limit(self):
        for _ in range(portal.OTP_SENDS_PER_WINDOW):
            self.assertIsNone(portal.issue_otp(MOBILE))
        self.assertIn("wait", portal.issue_otp(MOBILE))

    def test_mobile_format(self):
        self.assertTrue(portal.valid_mobile("9876543210"))
        for bad in ("98765", "1234567890", "98765432ab", "", None):
            self.assertFalse(portal.valid_mobile(bad))


if __name__ == "__main__":
    unittest.main()
