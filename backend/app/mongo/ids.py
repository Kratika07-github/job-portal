"""
Numeric ids like Postgres SERIAL, so URLs (/jobs/123) and the frontend stay the same.
One counter document per collection in `counters` (cluster 1): {_id: "jobs", seq: 74925}.
After the data copy, mongo_copy.py sets each counter to the highest id copied.
"""


def next_id(db, collection: str, n: int = 1) -> int:
    """Reserve n ids for `collection`; returns the first one (atomic, safe with many workers)."""
    doc = db["counters"].find_one_and_update(
        {"_id": collection}, {"$inc": {"seq": n}}, upsert=True, return_document=True)  # True = ReturnDocument.AFTER
    return doc["seq"] - n + 1


def set_at_least(db, collection: str, value: int) -> None:
    """Make sure the next id is above `value` (used after copying rows that already have ids)."""
    db["counters"].update_one({"_id": collection}, {"$max": {"seq": int(value)}}, upsert=True)
