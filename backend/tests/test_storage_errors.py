"""A full database (Atlas over quota) answers 503 with a plain message, not 500 (app/storage_errors.py)."""

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import BulkWriteError, OperationFailure

from app import storage_errors


def _app():
    app = FastAPI()
    app.add_exception_handler(OperationFailure, storage_errors.handle)

    @app.post("/full")
    def full():
        raise OperationFailure("you are over your space quota, using 512 MB of 512 MB", code=8000)

    @app.post("/bulk")
    def bulk():
        raise BulkWriteError({"writeErrors": [{"index": 0, "code": 8000,
                                               "errmsg": "you are over your space quota, using 513 MB of 512 MB"}]})

    @app.get("/other")
    def other():
        raise OperationFailure("Command failed: bad query", code=2)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    return TestClient(app, raise_server_exceptions=False)


class StorageErrorTests(unittest.TestCase):
    def test_quota_is_503_with_message(self):
        c = _app()
        for path in ("/full", "/bulk"):
            r = c.post(path)
            self.assertEqual(r.status_code, 503, path)
            self.assertEqual(r.json()["reason"], "storage_full")
            self.assertIn("database is full", r.json()["detail"])

    def test_other_database_errors_stay_500_and_reads_work(self):
        c = _app()
        self.assertEqual(c.get("/other").status_code, 500)
        self.assertEqual(c.get("/ok").json(), {"ok": True})

    def test_main_app_has_the_handler(self):
        from app.main import app

        self.assertIs(app.exception_handlers.get(OperationFailure), storage_errors.handle)


if __name__ == "__main__":
    unittest.main()
