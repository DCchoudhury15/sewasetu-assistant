# -*- coding: utf-8 -*-
"""Shared test setup. Tests run inside the app container against the compose database:

    docker compose exec app python -m unittest discover -s tests -v

Every test uses mobiles starting with 5 (not a valid Indian mobile, so never a
real applicant) and removes its rows afterwards.
"""

import app as portal

TEST_PREFIX = "5"


def valid_form(**over):
    data = {
        "applicant_name": "Test Applicant", "dob": "01/01/1950", "gender": "Female",
        "marital_status": "Widowed", "husband_name": "", "village": "Lakhipur",
        "block": "Sonari", "bank_account": "123456789012", "ifsc": "SBIN0003077",
    }
    data.update(over)
    return data


def cleanup():
    conn = portal.get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM audit_log WHERE application_id IN "
                "(SELECT id FROM applications WHERE mobile LIKE %s)", (TEST_PREFIX + "%",))
    cur.execute("DELETE FROM applications WHERE mobile LIKE %s", (TEST_PREFIX + "%",))
    cur.execute("DELETE FROM portal_users WHERE mobile LIKE %s", (TEST_PREFIX + "%",))
    cur.execute("DELETE FROM otps WHERE mobile LIKE %s", (TEST_PREFIX + "%",))
    conn.commit()
    cur.close(); conn.close()
