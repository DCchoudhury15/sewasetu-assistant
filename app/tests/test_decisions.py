# -*- coding: utf-8 -*-
import unittest

import app as portal
from tests.helpers import valid_form, cleanup

SONARI_OFFICER = {"username": "test.sonari", "full_name": "Test Officer",
                  "blocks": ["Sonari"], "superuser": False}


def make_application(mobile, **over):
    conn = portal.get_db(); cur = conn.cursor()
    _, cleaned = portal.validate_application(valid_form(**over), "/tmp/doc.pdf")
    app_id, _ = portal.create_application(cur, mobile, cleaned)
    conn.commit(); cur.close(); conn.close()
    return app_id


def decide(app_id, officer=SONARI_OFFICER, decision="APPROVED", reason="", note=""):
    conn = portal.get_db(); cur = conn.cursor()
    result = portal.decide_application(cur, app_id, officer, decision, reason, note)
    conn.commit(); cur.close(); conn.close()
    return result


def row(app_id, sql):
    conn = portal.get_db(); cur = conn.cursor()
    cur.execute(sql, (app_id,))
    r = cur.fetchone()
    cur.close(); conn.close()
    return r


class OfficerDecisions(unittest.TestCase):
    def setUp(self):
        cleanup()

    tearDown = setUp

    def test_approve_is_recorded_against_the_officer(self):
        app_id = make_application("5000000030")
        ok, _ = decide(app_id)
        self.assertTrue(ok)
        self.assertEqual(row(app_id, "SELECT status, decided_by FROM applications WHERE id = %s"),
                         ("APPROVED", "test.sonari"))
        self.assertEqual(row(app_id, "SELECT actor FROM audit_log WHERE application_id = %s "
                                     "AND action = 'APPROVED'"), ("officer:test.sonari",))

    def test_reject_needs_a_reason(self):
        app_id = make_application("5000000031")
        self.assertFalse(decide(app_id, decision="REJECTED")[0])
        self.assertFalse(decide(app_id, decision="REJECTED", reason="OTHER")[0])
        ok, _ = decide(app_id, decision="REJECTED", reason="AGE_PROOF_MISMATCH",
                       note="DOB on Aadhaar is 1968")
        self.assertTrue(ok)
        self.assertEqual(row(app_id, "SELECT reason_code FROM audit_log WHERE application_id = %s "
                                     "AND action = 'REJECTED'"), ("AGE_PROOF_MISMATCH",))

    def test_other_block_is_refused(self):
        app_id = make_application("5000000032", block="Khelua", village="Sialmari")
        ok, message = decide(app_id)
        self.assertFalse(ok)
        self.assertIn("not one of your blocks", message)

    def test_only_pending_can_be_decided(self):
        app_id = make_application("5000000033")
        decide(app_id)
        ok, message = decide(app_id, decision="REJECTED", reason="OTHER", note="x")
        self.assertFalse(ok)
        self.assertIn("only a pending", message)

    def test_underage_cannot_be_approved(self):
        app_id = make_application("5000000034")
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("UPDATE applications SET dob = '1970-01-01' WHERE id = %s", (app_id,))
        conn.commit(); cur.close(); conn.close()
        ok, message = decide(app_id)
        self.assertFalse(ok)
        self.assertIn("under 60", message)

    def test_login(self):
        self.assertIsNone(portal.authenticate_officer("nobody", "x"))
        self.assertIsNone(portal.authenticate_officer(portal.ADMIN_USERNAME, "wrong"))
        admin = portal.authenticate_officer(portal.ADMIN_USERNAME, portal.ADMIN_PASSWORD)
        self.assertEqual(admin["blocks"], portal.BLOCKS)


if __name__ == "__main__":
    unittest.main()
