"""Step 7: hand-run tools on MongoDB (app/mongo/registry.py, ingest backfills, English filter), on mongomock.
python -m pytest -q tests/test_mongo_tools.py"""

import sys
from unittest import mock

from app.mongo import codec
from tests.test_mongo_radar import MongoTestCase


class RegistryTests(MongoTestCase):
    def test_add_board_defaults_ids_and_duplicates(self):
        from app.mongo import registry

        a = registry.add_board(provider="greenhouse", slug="acme", company_name="Acme", discovered_via="seed")
        b = registry.add_board(provider="lever", slug="acme", company_name="Acme")
        self.assertIsNotNone(a)
        self.assertEqual(b["_id"], a["_id"] + 1)
        self.assertIsNone(registry.add_board(provider="greenhouse", slug="acme", company_name="Other"))
        stored = self.c1["ats_boards"].find_one({"provider": "greenhouse", "slug": "acme"})
        self.assertEqual(stored["status"], "unverified")
        self.assertTrue(stored["enabled"])
        self.assertEqual(stored["discovered_via"], "seed")
        self.assertIsNotNone(stored["discovered_at"])
        self.assertEqual(sorted(registry.board_keys()), [("greenhouse", "acme"), ("lever", "acme")])

    def test_find_targets_filters_and_order(self):
        from app.mongo import registry

        self.c1["target_companies"].insert_many([
            {"_id": 1, "name": "Zeta Staffing", "name_key": "zeta staffing", "priority": "P1", "ats_match": "none", "company_type": "Staffing firm"},
            {"_id": 2, "name": "Alpha", "name_key": "alpha", "priority": None, "ats_match": "none", "company_type": "Product"},
            {"_id": 3, "name": "Beta", "name_key": "beta", "priority": "P1", "ats_match": "confirmed", "company_type": "Recruiting"},
            {"_id": 4, "name": "Gamma", "name_key": "gamma", "priority": "P2", "ats_match": "possible"},
        ])
        names = lambda rows: [t.name for t in rows]  # noqa: E731
        self.assertEqual(names(registry.find_targets()), ["Beta", "Zeta Staffing", "Gamma", "Alpha"])  # missing last
        self.assertEqual(names(registry.find_targets(match="none", order=("name",))), ["Alpha", "Zeta Staffing"])
        self.assertEqual(names(registry.find_targets(staffing=True, order=("name",))), ["Beta", "Zeta Staffing"])
        self.assertEqual(names(registry.find_targets(not_matched=True, order=("name",))), ["Alpha", "Gamma", "Zeta Staffing"])
        self.assertEqual(names(registry.find_targets(match_in=("possible",))), ["Gamma"])
        self.assertEqual(names(registry.find_targets(name="ALP")), ["Alpha"])
        self.assertEqual(names(registry.find_targets(name="a.b")), [])  # regex characters are escaped

    def test_job_texts_reads_descriptions_from_cluster_2(self):
        from app.mongo import registry

        self.c1["jobs"].insert_many([{"_id": 1, "source": "t", "source_job_id": "1", "job_url": "https://x/1"},
                                     {"_id": 2, "source": "t", "source_job_id": "2", "job_url": "https://x/2"}])
        self.c2["job_texts"].insert_one({"_id": 1, "z": codec.pack_text("boards.greenhouse.io/acme")})
        got = {j["_id"]: d for j, d in registry.job_texts()}
        self.assertEqual(got, {1: "boards.greenhouse.io/acme", 2: None})


class BackfillTests(MongoTestCase):
    def setUp(self):
        super().setUp()
        self.c1["jobs"].insert_many([
            {"_id": 1, "source": "t", "source_job_id": "1", "title": "Data Engineer (Contract)", "employment_type": "Contract", "location_raw": "Austin, TX",
             "apply_url": None, "job_type": None, "country": None, "apply_emails": None},
            {"_id": 2, "source": "t", "source_job_id": "2", "title": "Nurse", "employment_type": "Full-time", "location_raw": "London, UK",
             "apply_url": None, "job_type": None, "country": None, "apply_emails": None},
        ])
        self.c2["job_texts"].insert_many([
            {"_id": 1, "z": codec.pack_text("Send your CV to jobs@acme-staffing.com")},
            {"_id": 2, "z": codec.pack_text("Apply on our site")},
        ])

    def test_job_types(self):
        from app.ingest.job_types import backfill, classify

        self.assertEqual(backfill(batch=1, log=self.log), 2)
        j1 = self.c1["jobs"].find_one({"_id": 1})
        self.assertEqual(j1["job_type"], classify("Contract", "Data Engineer (Contract)",
                                                  "Send your CV to jobs@acme-staffing.com"))

    def test_countries(self):
        from app.ingest.countries import backfill, country_of

        self.assertEqual(backfill(log=self.log), 2)
        self.assertEqual(self.c1["jobs"].find_one({"_id": 2})["country"], country_of("London, UK"))
        self.assertEqual(self.c1["jobs"].find_one({"_id": 1})["country"], country_of("Austin, TX"))

    def test_apply_email_dry_run_then_write(self):
        from app.ingest.apply_email import apply_emails_text, backfill

        expected = apply_emails_text("Send your CV to jobs@acme-staffing.com")
        dry = backfill(dry_run=True, log=self.log)
        self.assertEqual(dry["jobs"], 2)
        self.assertIsNone(self.c1["jobs"].find_one({"_id": 1})["apply_emails"])
        done = backfill(log=self.log)
        self.assertEqual(done["changed"], int(expected is not None))
        self.assertEqual(self.c1["jobs"].find_one({"_id": 1})["apply_emails"], expected)
        self.assertEqual(backfill(log=self.log)["changed"], 0)  # second run: nothing changes


class LanguageDeleteTests(MongoTestCase):
    def test_delete_takes_text_intel_and_assessment(self):
        from app.ingest import language

        self.c1["jobs"].insert_many([{"_id": 1, "source": "a", "source_job_id": "1", "title": "Data Engineer"},
                                     {"_id": 2, "source": "b", "source_job_id": "2", "title": "Ingeniero de datos"}])
        self.c2["job_texts"].insert_many([
            {"_id": 1, "z": codec.pack_text("We need Python and SQL experience for this role in our team.")},
            {"_id": 2, "z": codec.pack_text("Buscamos un ingeniero de datos con experiencia en Python y para el equipo "
                                            "de la empresa, con conocimientos de los sistemas que tenemos en la oficina.")},
        ])
        self.c1["job_intel"].insert_many([{"_id": 1}, {"_id": 2}])
        self.c1["job_assessments"].insert_one({"_id": 2})
        spanish = language.detect("Ingeniero de datos", codec.unpack_text(self.c2["job_texts"].find_one({"_id": 2})["z"]))
        with mock.patch.object(sys, "argv", ["language", "--delete"]), mock.patch("builtins.print"):
            self.assertEqual(language.main(), 0)
        left = sorted(d["_id"] for d in self.c1["jobs"].find())
        if spanish in ("en", None):
            self.skipTest("detector keeps this sample")
        self.assertEqual(left, [1])
        self.assertEqual([d["_id"] for d in self.c2["job_texts"].find()], [1])
        self.assertEqual([d["_id"] for d in self.c1["job_intel"].find()], [1])
        self.assertEqual(self.c1["job_assessments"].count_documents({}), 0)


class SalaryBackfillTests(MongoTestCase):
    def test_salary_backfill_explains_it_is_postgres_only(self):
        from app.ingest import backfill

        with mock.patch("builtins.print") as p:
            self.assertEqual(backfill.main(), 1)
        self.assertIn("raw job JSON is not stored", p.call_args[0][0])


class AddSourceTests(MongoTestCase):
    def test_add_source_once_with_defaults(self):
        from app.mongo.setup import add_source

        self.c1["sources"].insert_one({"_id": 43, "id": 43, "name": "jibe", "display_name": "Jibe", "enabled": True})
        from app.mongo import ids

        ids.set_at_least(self.c1, "sources", 43)
        doc = add_source("newboard", "New Board", "https://example.org", enabled=False)
        self.assertEqual(doc["id"], 44)
        stored = self.c1["sources"].find_one({"name": "newboard"})
        self.assertFalse(stored["enabled"])
        self.assertEqual((stored["status"], stored["access_status"], stored["failure_count"]), ("never_run", "approved", 0))
        self.assertIsNone(add_source("newboard", "Again", "https://example.org"))
        self.assertEqual(self.c1["sources"].count_documents({}), 2)
