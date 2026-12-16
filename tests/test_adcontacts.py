"""Published contact extraction from Australian job ads."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from adcontacts import extract, extract_from_job  # noqa: E402


class AdContactsTests(unittest.TestCase):
    def test_contact_details(self):
        examples = [
            ("For further information please contact Jane Smith, Senior Engineer, on "
             "(08) 9222 1234 or Jane.Smith@Water.WA.Gov.Au.",
             [("name", "Jane Smith"), ("phone", "+61892221234"),
              ("email", "jane.smith@water.wa.gov.au")]),
            ("Please call John O'Neil on 08 6551 1234.",
             [("name", "John O'Neil"), ("phone", "+61865511234")]),
            ("For more information, reach out to Priya Kumar (Recruitment Advisor).",
             [("name", "Priya Kumar")]),
            ("Enquiries to: Alex McDonald-Smith on 0412 345 678.",
             [("name", "Alex McDonald-Smith"), ("phone", "+61412345678")]),
            ("For an informal chat, speak with Anne Marie MacLeod.",
             [("name", "Anne Marie MacLeod")]),
            ("Contact Zoë O’Connor – Project Director on +61 (0) 8 9222 1234.",
             [("name", "Zoë O’Connor"), ("phone", "+61892221234")]),
            ("Call us from overseas on +61 (08) 9222 1234.",
             [("phone", "+61892221234")]),
            ("Phone +61 (2) 9123-4567 during NSW business hours.",
             [("phone", "+61291234567")]),
            ("Melbourne office: 0391234567.", [("phone", "+61391234567")]),
            ("Call (07) 3123-4567 about the Brisbane roster.", [("phone", "+61731234567")]),
            ("SMS +61-412-345-678 to arrange a chat.", [("phone", "+61412345678")]),
            ("Questions? Email <Hiring+Perth@WestCo.com.au>.",
             [("email", "hiring+perth@westco.com.au")]),
            ("Contact Us or call the Contact Centre. Apply Now.", []),
            ("Contact the South Perth office or contact Perth Gardens Pty Ltd.", []),
            ("Please contact South Coast Civil Pty Ltd for tender enquiries.", []),
            ("ABN 08 9222 1234 5. Quote job reference 0892221234.", []),
            ("Salary: $0822221234. Closing 04/12/2026. Location: Perth WA 6000.", []),
            ("Position No. 0412345678. Vacancy ID 0892221234.", []),
            ("Do not respond to NOREPLY@westco.com.au, no-reply@westco.com.au "
             "or donotreply@westco.com.au.", []),
            ("Footer addresses: privacy@westco.com.au, legal@westco.com.au, "
             "unsubscribe@westco.com.au, abuse@westco.com.au, postmaster@westco.com.au.", []),
            ("The sample form says applicant@example.com. Logo: name@2x.png.", []),
            ("Email jane [at] westco [dot] com [dot] au.", []),
            ("A Privacy Analyst is required. Email jobs@westco.com.au.\n\nPrivacy:\n"
             "Contact Data Officer on 08 9222 0000.",
             [("email", "jobs@westco.com.au")]),
            ("Call (08) 9222 1234.\nEqual Employment Opportunity\n"
             "Questions to equity@westco.com.au.", [("phone", "+61892221234")]),
            ("Contact Mark Evans on 0892221234 or +61 8 9222 1234. "
             "Contact Mark Evans again.", [("name", "Mark Evans"), ("phone", "+61892221234")]),
        ]
        for ad, expected in examples:
            with self.subTest(ad=ad):
                self.assertEqual([(item["kind"], item["value"]) for item in extract(ad)], expected)

    def test_generic_mailboxes(self):
        for local in ("careers", "jobs", "recruitment", "hr", "info", "admin", "apply", "talent"):
            with self.subTest(local=local):
                email = f"{local}@westco.com.au"
                self.assertEqual(extract(f"Send enquiries to {email}.")[0]["generic"], True)
        self.assertFalse(extract("Email jo@westco.com.au.")[0]["generic"])

    def test_roles_explicit_name_and_sentence_boundary(self):
        sentence = ("Contact Jane Smith, Senior Engineer, on 08 9222 1234 or "
                    "reach out to Priya Kumar (Recruitment Advisor) at priya@westco.com.au.")
        jane, phone, priya, email, separate = extract(sentence + " Email jobs@westco.com.au.")
        self.assertEqual(jane["role"], "Senior Engineer")
        self.assertEqual(priya["role"], "Recruitment Advisor")
        self.assertEqual(phone["with"], "Jane Smith")
        self.assertEqual(email["with"], "Priya Kumar")
        self.assertNotIn("with", separate)
        self.assertEqual(email["quote"], sentence)

    def test_no_association_by_proximity(self):
        for ad, index in (
            ("Contact Jane Smith for details or email jobs@westco.com.au.", -1),
            ("Contact Jane Smith on 0412 345 678; email jobs@westco.com.au.", -1),
            ("Call 0412 345 678 or contact Jane Smith.", 0),
            ("Contact Jane Smith and call the office on 0412 345 678.", -1),
        ):
            with self.subTest(ad=ad):
                self.assertNotIn("with", extract(ad)[index])

    def test_long_quote_includes_contact(self):
        ad = " " + "Wheatbelt region " * 25 + "or email jobs@westco.com.au " + "during office hours " * 15
        contact, = extract(ad)
        quote = contact["quote"]
        self.assertLessEqual(len(quote), 200)
        self.assertIn(contact["value"], quote)
        self.assertIn(quote, ad)
        self.assertEqual(quote, quote.strip())

    def test_job_description_and_teaser(self):
        job = {"key": "seek:123", "url": "https://www.seek.com.au/job/123",
               "description": "Email Jobs@WestCo.com.au about the role.",
               "teaser": "Email jobs@westco.com.au or ring 0412 345 678."}
        results = extract_from_job(job)
        self.assertEqual([item["value"] for item in results], ["jobs@westco.com.au", "+61412345678"])
        self.assertEqual(results[0]["quote"], job["description"])
        self.assertTrue(all(item["key"] == job["key"] and item["url"] == job["url"]
                            for item in results))
        self.assertEqual(extract_from_job({"description": None}), [])
