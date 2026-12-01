"""Mongo connections: one client per cluster, created once. The URIs come from .env and are never printed."""

from functools import lru_cache

from app.config import get_settings


@lru_cache
def _client(uri: str):
    from pymongo import MongoClient  # imported here so the Postgres app runs without pymongo installed

    # timeouts: a dead connection raises (pymongo retries reads / writes once) instead of hanging the app forever
    return MongoClient(uri, tz_aware=True, appname="ziventra-job-portal", serverSelectionTimeoutMS=20_000,
                       connectTimeoutMS=20_000, socketTimeoutMS=120_000)


def cluster_uris() -> list[str]:
    """[cluster 1, cluster 2] in order; cluster 2 only if MONGODB_URI_OVERFLOW is set."""
    s = get_settings()
    if not s.mongodb_uri_main:
        raise RuntimeError("MONGODB_URI_MAIN is not set in .env")
    return [u for u in (s.mongodb_uri_main, s.mongodb_uri_overflow) if u]


def cluster_dbs() -> list:
    """The job_portal database on every cluster, cluster 1 first."""
    name = get_settings().mongodb_db
    return [_client(u)[name] for u in cluster_uris()]


def main_db():
    """Cluster 1: live data (and the router / counters bookkeeping)."""
    return cluster_dbs()[0]


def ping() -> list[str]:
    """'cluster 1: ok' lines (for a health check); raises if a cluster does not answer."""
    out = []
    for i, db in enumerate(cluster_dbs(), 1):
        db.client.admin.command("ping")
        out.append(f"cluster {i}: ok")
    return out
