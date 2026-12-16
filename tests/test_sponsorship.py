"""Sponsorship and work eligibility evidence from fictional Australian ads."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from sponsorship import classify, classify_job


class TestSponsorship(unittest.TestCase):
    def test_explicit_offers(self):
        for ad in (
            "Visa sponsorship available for our regional NSW practice.",
            "We will sponsor the right candidate.",
            "482/494/186 sponsorship.",
            "TSS visa.",
            "Benefits: Skills in Demand visa.",
            "Employer sponsorship is available.",
            "We're open to sponsorship for this Perth role.",
            "VISA SPONSORSHIP: AVAILABLE!",
            "Occupational Therapist – 482 sponsorship.",
        ):
            with self.subTest(ad=ad):
                self.assertEqual(classify(ad), {
                    "verdict": "yes", "quotes": [ad],
                    "signals": [{"kind": "sponsorship_offer", "quote": ad}],
                })

    def test_questions_are_not_offers(self):
        for question in ("Is visa sponsorship available?", "Are you open to sponsorship?",
                         "482 sponsorship?", "Do we offer sponsorship?", "TSS visa available?",
                         "Is sponsorship available, but only for some roles?"):
            with self.subTest(question=question):
                self.assertEqual(classify(question)["verdict"], "not_stated")
                self.assertEqual(classify(question + " We offer sponsorship.")["verdict"], "yes")

    def test_questions_without_question_mark_are_not_offers(self):
        for question in ("Q: is visa sponsorship available", "Is 482 sponsorship available",
                         "Do you offer visa sponsorship", "Will we provide sponsorship"):
            with self.subTest(question=question):
                self.assertEqual(classify(question)["verdict"], "not_stated")
        self.assertEqual(classify("We can offer 482 sponsorship.")["verdict"], "yes")

    def test_refusals(self):
        for ad in (
            "No sponsorship for this vacancy.",
            "Sponsorship is not available.",
            "Unfortunately we are unable to sponsor.",
            "We are not able to offer sponsorship.",
            "We can’t provide visa sponsorship for this contract.",
            "No 482 sponsorship is available.",
            "We're not open to sponsorship for this vacancy.",
            "Visa sponsorship won’t be offered.",
        ):
            with self.subTest(ad=ad):
                result = classify(ad)
                self.assertEqual(result["verdict"], "no")
                self.assertEqual(result["signals"], [{"kind": "sponsorship_refusal", "quote": ad}])
                self.assertNotIn("requires", result)

    def test_eligibility_requirements(self):
        for ad, requires in (
            ("Applicants must be an Australian citizen.", ["citizen"]),
            ("You must have Permanent Residency.", ["permanent_resident"]),
            ("Applicants must be Australian citizens or permanent residents.", ["citizen", "permanent_resident"]),
            ("You must hold full working rights.", ["australian_work_rights"]),
            ("Applications are open only to candidates with existing work rights.", ["australian_work_rights"]),
            ("You must have the right to work in Australia.", ["australian_work_rights"]),
            ("Applicants must hold or be eligible to obtain a Baseline security clearance.", ["baseline_clearance"]),
            ("NV1/NV2 clearance required for this Canberra engagement.", ["nv1", "nv2"]),
            ("The successful applicant must be eligible to obtain Positive Vetting (PV).", ["pv"]),
            ("You must be an Australian citizen, permanent resident or hold a valid visa.", ["australian_work_rights"]),
        ):
            with self.subTest(ad=ad):
                result = classify(ad)
                self.assertEqual(result["verdict"], "no")
                self.assertEqual(result["requires"], requires)
                self.assertEqual(result["signals"], [{"kind": "eligibility_requirement", "quote": ad}])

    def test_conditional_and_conflicting_evidence(self):
        conditional = "sponsorship_conditional"
        offer = "sponsorship_offer"
        requirement = "eligibility_requirement"
        refusal = "sponsorship_refusal"
        for ad, kinds in (
            ("Sponsorship may be considered.", [conditional]),
            ("Sponsorship could be discussed for exceptional candidates.", [conditional]),
            ("You must have the right to work in Australia. Visa sponsorship is available.", [requirement, offer]),
            ("Visa sponsorship is available, but this particular site offers no sponsorship.", [offer, refusal]),
        ):
            with self.subTest(ad=ad):
                result = classify(ad)
                self.assertEqual(result["verdict"], "ambiguous")
                self.assertEqual([signal["kind"] for signal in result["signals"]], kinds)
                self.assertEqual(result["quotes"], list(dict.fromkeys(signal["quote"] for signal in result["signals"])))

    def test_unrelated_or_non_mandatory_language(self):
        for ad in (
            "Partner with leading brands to sponsor our events.",
            "Corporate sponsorship available for our awards night.",
            "You will be the primary contact for our sponsoring partner.",
            "We sponsor professional development and industry memberships.",
            "We cannot sponsor events while the venue is being refurbished.",
            "Process TSS visa applications on behalf of our clients.",
            "Australian citizenship is not required for this role.",
            "You must be able to work weekends.",
            "Manage 482 client accounts and build a baseline schedule.",
            "The role is full-time in Parramatta.",
            "PV installer and battery technician.",
            "PR Specialist – Perth CBD.",
        ):
            with self.subTest(ad=ad):
                self.assertEqual(classify(ad), {"verdict": "not_stated", "quotes": [], "signals": []})

    def test_literal_quotes_are_bounded_and_keep_evidence(self):
        first = "Join our team " + "across rural and regional Australia " * 8 + "— no sponsorship."
        second = "Applicants must hold NV1."
        result = classify(f"{first}\n• {second}")
        quote, next_quote = result["quotes"]
        self.assertEqual(next_quote, second)
        self.assertIn(quote, first)
        self.assertIn("no sponsorship", quote)
        self.assertLessEqual(len(quote), 200)

    def test_classify_job_uses_all_three_ad_fields_and_key(self):
        job = {
            "key": "seek:123", "id": "123",
            "title": "Radiographer – 482 sponsorship",
            "description": "You must have the right to work in Australia.",
            "teaser": "Sponsorship could be discussed for exceptional candidates.",
        }
        result = classify_job(job)
        self.assertEqual(result["key"], job["key"])
        self.assertEqual(result["verdict"], "ambiguous")
        self.assertEqual(result["quotes"], [job[field] for field in ("description", "teaser", "title")])
        self.assertEqual(classify_job({"key": "linkedin:2", "description": None}), {
            "key": "linkedin:2", "verdict": "not_stated", "quotes": [], "signals": [],
        })


if __name__ == "__main__":
    unittest.main()
