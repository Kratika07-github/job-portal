"""S3 archive of old jobs (app/archive/s3.py) on mongomock + a fake S3: no AWS, no network.
python -m pytest -q tests/test_archive.py"""

import gzip
import json
import types
from datetime import timedelta
from unittest import mock

from app.archive import s3 as S3
from app.mongo import codec
from tests.test_mongo_radar import NOW, MongoTestCase

REAL_HEALTH = S3.health  # the test base switches health() off; the real one is tested here


def settings(**kw):
    base = dict(jobs_archive="s3", aws_region="ap-south-1", aws_access_key_id="k", aws_secret_access_key="s",
                aws_s3_bucket_name="bucket", archive_prefix="jobs")
    base.update(kw)
    return types.SimpleNamespace(**base)


class FakeS3:
    def __init__(self, fail_days=(), wrong_size=False):
        self.objects, self.fail_days, self.wrong_size = {}, set(fail_days), wrong_size

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        if any(f"/{d}/" in key for d in self.fail_days):
            raise ConnectionError("network down")
        with open(path, "rb") as fh:
            self.objects[(bucket, key)] = (fh.read(), ExtraArgs)

    def head_object(self, Bucket, Key):
        n = len(self.objects[(Bucket, Key)][0])
        return {"ContentLength": n + (1 if self.wrong_size else 0)}

    def lines(self, key):
        return [json.loads(x) for x in gzip.decompress(self.objects[("bucket", key)][0]).decode().splitlines()]


class ArchiveTests(MongoTestCase):
    def setUp(self):
        super().setUp()
        old1, old2, new = NOW - timedelta(days=6), NOW - timedelta(days=5), NOW - timedelta(days=1)
        self.c1["jobs"].insert_many([
            {"_id": 1, "id": 1, "source": "lever", "source_job_id": "a:1", "title": "SAP", "posted_at": old1,
             "first_seen_at": old1},
            {"_id": 2, "id": 2, "source": "lever", "source_job_id": "a:2", "title": "Java", "posted_at": old1,
             "first_seen_at": old1},
            {"_id": 3, "id": 3, "source": "lever", "source_job_id": "a:3", "title": "No date", "posted_at": None,
             "first_seen_at": old2},
            {"_id": 4, "id": 4, "source": "lever", "source_job_id": "a:4", "title": "Fresh", "posted_at": new,
             "first_seen_at": new},
        ])
        self.c2["job_texts"].insert_many([{"_id": i, "z": codec.pack_text(f"desc {i}")} for i in (1, 2, 3, 4)])
        self.c1["job_intel"].insert_one({"_id": 1, "role_family": "sap", "data_z": codec.pack_json({"x": 1})})
        self.c1["job_assessments"].insert_one({"_id": 1, "classification": "Review", "data_z": codec.pack_json({"y": 2})})
        self.fake = FakeS3()
        for p in (mock.patch.object(S3, "_s", return_value=settings()),
                  mock.patch.object(S3, "client", return_value=self.fake)):
            p.start()
            self.addCleanup(p.stop)

    def day(self, days_ago):
        return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d")

    def test_folders_by_posting_day_then_delete(self):
        out = S3.archive_and_delete(4, now=NOW, log=self.log)
        self.assertEqual((out["old"], out["archived"], out["deleted"], out["files"]), (3, 3, 3, 2))
        keys = sorted(k for _, k in self.fake.objects)
        stamp = NOW.strftime("%Y-%m-%d-%H%M%S")
        self.assertEqual(keys, [f"jobs/{self.day(6)}/part-{stamp}.jsonl.gz", f"jobs/{self.day(5)}/part-{stamp}.jsonl.gz"])
        first = self.fake.lines(keys[0])
        self.assertEqual(sorted(r["job"]["id"] for r in first), [1, 2])
        rec = next(r for r in first if r["job"]["id"] == 1)
        self.assertEqual(rec["description"], "desc 1")
        self.assertEqual(rec["intel"]["data"], {"x": 1})
        self.assertNotIn("data_z", rec["intel"])
        self.assertEqual(rec["assessment"]["data"], {"y": 2})
        self.assertEqual([r["job"]["id"] for r in self.fake.lines(keys[1])], [3])  # no posted_at: first-seen day
        # deleted with description, intel and assessment; the fresh job stays
        self.assertEqual([d["_id"] for d in self.c1["jobs"].find()], [4])
        self.assertEqual([d["_id"] for d in self.c2["job_texts"].find()], [4])
        self.assertEqual(self.c1["job_intel"].count_documents({}), 0)
        run = self.c1["archive_runs"].find_one()
        self.assertTrue(run["ok"])
        self.assertEqual(run["jobs"], 3)

    def test_failed_day_is_kept_for_next_run(self):
        self.fake.fail_days = {self.day(6)}
        out = S3.archive_and_delete(4, now=NOW, log=self.log)
        self.assertEqual((out["archived"], out["deleted"], out["failed_days"]), (1, 1, 1))
        self.assertEqual(sorted(d["_id"] for d in self.c1["jobs"].find()), [1, 2, 4])  # day 6 kept
        self.assertFalse(self.c1["archive_runs"].find_one()["ok"])
        problem = REAL_HEALTH()
        self.assertEqual(problem["level"], "warning")
        self.assertIn("network down", problem["message"])
        self.fake.fail_days = set()
        later = NOW + timedelta(hours=3)
        again = S3.archive_and_delete(4, now=later, log=self.log)
        self.assertEqual(again["deleted"], 2)
        self.assertIsNone(REAL_HEALTH())  # last run ok again

    def test_size_mismatch_keeps_jobs(self):
        self.fake.wrong_size = True
        out = S3.archive_and_delete(4, now=NOW, log=self.log)
        self.assertEqual((out["deleted"], out["failed_days"]), (0, 2))
        self.assertEqual(self.c1["jobs"].count_documents({}), 4)

    def test_dry_run_writes_nothing(self):
        out = S3.archive_and_delete(4, now=NOW, log=self.log, dry_run=True)
        self.assertEqual((out["archived"], out["files"], out["deleted"]), (3, 2, 0))
        self.assertEqual(self.fake.objects, {})
        self.assertEqual(self.c1["jobs"].count_documents({}), 4)
        self.assertEqual(self.c1["archive_runs"].count_documents({}), 0)

    def test_missing_keys_delete_nothing(self):
        with mock.patch.object(S3, "_s", return_value=settings(aws_s3_bucket_name="", aws_secret_access_key="")):
            out = S3.archive_and_delete(4, now=NOW, log=self.log)
            problem = REAL_HEALTH()
        self.assertEqual(out["deleted"], 0)
        self.assertEqual(self.c1["jobs"].count_documents({}), 4)
        self.assertEqual(problem["level"], "critical")
        self.assertIn("AWS_SECRET_ACCESS_KEY, AWS_S3_BUCKET_NAME not set", problem["message"])

    def test_cleanup_uses_archive_or_deletes_when_off(self):
        from app.ingest import cleanup

        with mock.patch("app.config.get_settings", return_value=settings()), \
                mock.patch.object(S3, "archive_and_delete", return_value={"deleted": 3}) as arch:
            self.assertEqual(cleanup.delete_old_jobs(None, 4, log=self.log), 3)
        arch.assert_called_once()
        with mock.patch("app.config.get_settings", return_value=settings(jobs_archive="off")), \
                mock.patch("app.mongo.radar.delete_old_jobs", return_value=3) as plain:
            self.assertEqual(cleanup.delete_old_jobs(None, 4, log=self.log), 3)
        plain.assert_called_once()
        self.assertEqual(self.fake.objects, {})
