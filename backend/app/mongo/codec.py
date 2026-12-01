"""
Lossless zlib packing for the two big fields (30 Nov decision, Atlas Free counts uncompressed size):
- jobs.description -> collection `job_texts` in cluster 2: {_id: job id, z: <zlib bytes>}
- job_intel.data   -> field `data_z` (zlib of the JSON); requisition_id / text_simhash / multi_location are also
  kept as plain fields (`req_id`, `text_simhash`, `multi_location`) because dedup queries them.
unpack(pack(x)) == x for every string; JSON round-trips exactly (same keys, same values).
"""

import json
import zlib

LEVEL = 6


def pack_text(text: str | None) -> bytes | None:
    return None if text is None else zlib.compress(text.encode("utf-8"), LEVEL)


def unpack_text(blob) -> str | None:
    return None if blob is None else zlib.decompress(bytes(blob)).decode("utf-8")


def pack_json(obj) -> bytes | None:
    if obj is None:
        return None
    return zlib.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), LEVEL)


def unpack_json(blob):
    return None if blob is None else json.loads(zlib.decompress(bytes(blob)).decode("utf-8"))


def _value(obj, key):
    v = (obj or {}).get(key)
    return v.get("value") if isinstance(v, dict) else v


def intel_plain_fields(data: dict | None) -> dict:
    """The parts of job_intel.data that queries need, kept uncompressed."""
    return {"req_id": _value(data, "requisition_id"), "text_simhash": (data or {}).get("text_simhash"),
            "multi_location": _value(data, "multi_location")}
