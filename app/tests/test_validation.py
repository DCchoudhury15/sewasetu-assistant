# -*- coding: utf-8 -*-
import unittest
from datetime import date, timedelta

import app as portal
from tests.helpers import valid_form


def errors_for(**over):
    return portal.validate_application(valid_form(**over), "/tmp/doc.pdf")[0]


def dob_for_age(years, days_extra=0):
    today = portal.now_ist().date()
    d = date(today.year - years, today.month, min(today.day, 28)) - timedelta(days=days_extra)
    return d.strftime("%d/%m/%Y")


class ValidationRules(unittest.TestCase):
    def test_valid_form_passes(self):
        self.assertEqual(errors_for(), [])

    def test_age_boundary(self):
        self.assertEqual(errors_for(dob=dob_for_age(60)), [])
        self.assertIn("applicant must be 60 years of age or above",
                      errors_for(dob=dob_for_age(59, 300)))

    def test_ifsc_required_and_defunct_codes(self):
        self.assertIn("IFSC code is required", errors_for(ifsc=""))
        self.assertTrue(any("no longer works" in e for e in errors_for(ifsc="UTBI0PUR281")))
        self.assertTrue(any("11 characters" in e for e in errors_for(ifsc="UTBI0PUR2819")))

    def test_gender_and_marital_status(self):
        self.assertTrue(any("gender" in e for e in errors_for(gender="")))
        self.assertTrue(any("marital" in e for e in errors_for(marital_status="Divorcee")))

    def test_lengths(self):
        self.assertTrue(any("village must be 100" in e for e in errors_for(village="x" * 101)))
        self.assertTrue(any("full name must be 100" in e for e in errors_for(applicant_name="x" * 101)))

    def test_impossible_dates(self):
        self.assertIn("date of birth cannot be in the future", errors_for(dob="01/01/2090"))
        self.assertTrue(any("over 120" in e for e in errors_for(dob="01/01/1890")))
        self.assertIn("date of birth must be given as DD/MM/YYYY", errors_for(dob="1955"))

    def test_document_and_block(self):
        self.assertIn("age proof document is required",
                      portal.validate_application(valid_form(), "")[0])
        self.assertTrue(any("block must be" in e for e in errors_for(block="Jorhat")))


if __name__ == "__main__":
    unittest.main()
