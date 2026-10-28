# -*- coding: utf-8 -*-
import os
import unittest

import app as portal

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class AgeProofUpload(unittest.TestCase):
    def test_name_from_upload_cannot_leave_the_folder(self):
        error, path = portal.store_age_proof("5000000010", "../../app/app.png", PNG)
        self.assertIsNone(error)
        self.assertEqual(os.path.dirname(path), portal.UPLOAD_DIR)
        os.remove(path)

    def test_two_uploads_do_not_overwrite(self):
        _, a = portal.store_age_proof("5000000010", "aadhaar.png", PNG)
        _, b = portal.store_age_proof("5000000010", "aadhaar.png", PNG)
        self.assertNotEqual(a, b)
        os.remove(a); os.remove(b)

    def test_renamed_file_is_refused(self):
        error, path = portal.store_age_proof("5000000010", "photo.jpg", b"MZ\x90\x00 not a jpeg")
        self.assertIn("not a real JPG", error)
        self.assertIsNone(path)

    def test_wrong_type_and_size(self):
        self.assertIsNotNone(portal.store_age_proof("5000000010", "a.exe", PNG)[0])
        big = b"%PDF" + b"0" * portal.MAX_DOC_BYTES
        self.assertIn("5 MB", portal.store_age_proof("5000000010", "a.pdf", big)[0])


if __name__ == "__main__":
    unittest.main()
