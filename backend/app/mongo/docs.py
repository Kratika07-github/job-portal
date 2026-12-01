"""
Doc: a Mongo document you can use like the old SQLAlchemy objects (board.slug, run.status = "ok").
Changed fields are remembered; save(doc) writes only those ($set) to the collection the doc came from.
Names starting with "_" (e.g. run._changed) are plain Python attributes and are never saved.
A missing field reads as None, like a NULL column.
"""


class Doc(dict):
    def __init__(self, data=None, col=None):
        super().__init__(data or {})
        object.__setattr__(self, "_col", col)
        object.__setattr__(self, "_dirty", set())

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "id":
            return self.get("id", self.get("_id"))
        return self.get(name)

    def __setattr__(self, name, value):
        if name.startswith("_"):
            object.__setattr__(self, name, value)
            return
        self[name] = value
        self._dirty.add(name)


def wrap(docs, col) -> list[Doc]:
    return [Doc(d, col) for d in docs]


def save(doc: Doc) -> bool:
    """Write the changed fields; returns True if something was written."""
    if not doc._dirty or doc._col is None:
        return False
    doc._col.update_one({"_id": doc["_id"]}, {"$set": {k: doc[k] for k in doc._dirty}})
    doc._dirty.clear()
    return True


def to_model(model, doc: dict, **extra):
    """An API model (pydantic) from a MongoDB document: missing fields are None (like NULL), id = _id if absent."""
    data = {name: doc.get(name) for name in model.model_fields if name in doc}
    if "id" in model.model_fields and "id" not in data:
        data["id"] = doc.get("_id")
    for name, field in model.model_fields.items():
        if name not in data and field.is_required():
            data[name] = None
    data.update(extra)
    return model.model_validate(data)
