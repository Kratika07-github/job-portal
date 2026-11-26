"""Apply e-mails from job posts: python -m unittest tests.test_apply_email -v"""

import unittest

from app.ingest.apply_email import apply_emails, apply_emails_text


class ApplyEmails(unittest.TestCase):
    def test_send_resume_two_addresses(self):
        self.assertEqual(apply_emails("Interested? Send your resume to Jobs@Acme.com or priya.k@acme.com."),
                         ["jobs@acme.com", "priya.k@acme.com"])

    def test_mailto_apply_link(self):
        self.assertEqual(apply_emails("", "mailto:careers@acme.com?subject=Hi"), ["careers@acme.com"])

    def test_mailto_and_text_not_repeated(self):
        self.assertEqual(apply_emails("Email your CV to careers@acme.com", "mailto:careers@acme.com"),
                         ["careers@acme.com"])

    def test_accommodation_skipped(self):
        self.assertEqual(apply_emails("Applicants needing reasonable accommodation email talent@acme.com."), [])
        self.assertEqual(apply_emails("For accommodations contact accommodations@acme.com."), [])

    def test_fraud_and_spam_notices_skipped(self):
        self.assertEqual(apply_emails("To report recruitment fraud, write to report-a-spam@crescolabs.com."), [])
        self.assertEqual(apply_emails("Beware of scams: we will only contact you from careers@simplisafe.com and "
                                      "never ask for payment during the application process."), [])

    def test_no_apply_words(self):
        self.assertEqual(apply_emails("Great team. Questions about the office: office@acme.in"), [])

    def test_noreply_image_example(self):
        self.assertEqual(apply_emails("Apply now. logo@2x.png noreply@acme.com your.name@example.com"), [])

    def test_hn_style_post(self):
        self.assertEqual(apply_emails("Acme | Senior Rust Engineer | REMOTE | email me at founder@acme.dev"),
                         ["founder@acme.dev"])

    def test_empty(self):
        self.assertEqual(apply_emails(None, None), [])

    def test_stored_form(self):
        self.assertEqual(apply_emails_text("Send your CV to a@acme.com or b@acme.com"), "a@acme.com, b@acme.com")
        self.assertIsNone(apply_emails_text("No email here."))


if __name__ == "__main__":
    unittest.main()
