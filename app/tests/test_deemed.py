# -*- coding: utf-8 -*-
import unittest
from datetime import timedelta

import app as portal
from scripts import deemed_approval
from tests.helpers import valid_form, cleanup


class DeemedApproval(unittest.TestCase):
    def setUp(self):
        cleanup()

    tearDown = setUp

    def test_overdue_application_is_deemed_once_with_one_audit_row(self):
        conn = portal.get_db(); cur = conn.cursor()
        _, cleaned = portal.validate_application(valid_form(), "/tmp/doc.pdf")
        app_id, _ = portal.create_application(cur, "5000000050", cleaned)
        cur.execute("UPDATE applications SET submitted_at = %s WHERE id = %s",
                    (portal.now_ist() - timedelta(days=portal.SLA_DAYS, hours=1), app_id))
        conn.commit()
        deemed_approval.main()
        deemed_approval.main()
        cur.execute("SELECT status FROM applications WHERE id = %s", (app_id,))
        self.assertEqual(cur.fetchone()[0], "DEEMED_APPROVED")
        cur.execute("SELECT count(*) FROM audit_log WHERE application_id = %s "
                    "AND action = 'DEEMED_APPROVED'", (app_id,))
        self.assertEqual(cur.fetchone()[0], 1)
        cur.close(); conn.close()

    def test_application_inside_the_window_stays_pending(self):
        conn = portal.get_db(); cur = conn.cursor()
        _, cleaned = portal.validate_application(valid_form(), "/tmp/doc.pdf")
        app_id, _ = portal.create_application(cur, "5000000051", cleaned)
        cur.execute("UPDATE applications SET submitted_at = %s WHERE id = %s",
                    (portal.now_ist() - timedelta(days=portal.SLA_DAYS - 1), app_id))
        conn.commit()
        deemed_approval.main()
        cur.execute("SELECT status FROM applications WHERE id = %s", (app_id,))
        self.assertEqual(cur.fetchone()[0], "PENDING")
        cur.close(); conn.close()


if __name__ == "__main__":
    unittest.main()
