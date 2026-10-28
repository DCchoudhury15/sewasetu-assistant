# -*- coding: utf-8 -*-
import threading
import unittest

import psycopg2

import app as portal
from tests.helpers import valid_form, cleanup


class OneLiveApplicationPerMobile(unittest.TestCase):
    def setUp(self):
        cleanup()

    tearDown = setUp

    def submit(self, mobile, results):
        conn = portal.get_db()
        cur = conn.cursor()
        try:
            errors, cleaned = portal.validate_application(valid_form(), "/tmp/doc.pdf")
            self.assertEqual(errors, [])
            results.append(("ok", portal.create_application(cur, mobile, cleaned)))
            conn.commit()
        except portal.ActiveApplicationExists as e:
            conn.rollback()
            results.append(("exists", e.existing))
        finally:
            cur.close(); conn.close()

    def test_two_submissions_at_once_make_one_application(self):
        results = []
        threads = [threading.Thread(target=self.submit, args=("5000000001", results))
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(r[0] for r in results), ["exists"] * 7 + ["ok"])
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("SELECT count(*) FROM applications WHERE mobile = '5000000001'")
        self.assertEqual(cur.fetchone()[0], 1)
        cur.close(); conn.close()

    def test_database_refuses_a_second_live_application(self):
        # Even code that skips create_application cannot add a second live one.
        results = []
        self.submit("5000000002", results)
        conn = portal.get_db(); cur = conn.cursor()
        with self.assertRaises(psycopg2.errors.UniqueViolation):
            cur.execute("INSERT INTO applications (application_no, mobile, status) "
                        "VALUES ('SSPTEST00001', '5000000002', 'PENDING')")
        conn.rollback(); cur.close(); conn.close()

    def test_application_numbers_are_unique(self):
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("SELECT application_no FROM applications LIMIT 1")
        taken = cur.fetchone()[0]
        with self.assertRaises(psycopg2.errors.UniqueViolation):
            cur.execute("INSERT INTO applications (application_no, mobile, status) "
                        "VALUES (%s, '5000000003', 'WITHDRAWN')", (taken,))
        conn.rollback(); cur.close(); conn.close()

    def test_same_person_from_another_mobile_is_refused(self):
        results = []
        self.submit("5000000005", results)
        self.submit("5000000006", results)
        self.assertEqual(results[0][0], "ok")
        self.assertEqual(results[1][0], "exists")

    def test_withdrawn_application_does_not_block(self):
        results = []
        self.submit("5000000004", results)
        conn = portal.get_db(); cur = conn.cursor()
        cur.execute("UPDATE applications SET status = 'WITHDRAWN' WHERE mobile = '5000000004'")
        conn.commit(); cur.close(); conn.close()
        self.submit("5000000004", results)
        self.assertEqual([r[0] for r in results], ["ok", "ok"])


if __name__ == "__main__":
    unittest.main()
