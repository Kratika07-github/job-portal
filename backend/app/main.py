from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import OperationFailure

from app import auth, storage_errors
from app.config import get_settings
from app.routes import (admin, agents, ats, command_center, companies, contacts, events, forecast_offers, intel,
                        intel_reports, jobs, notifications, opportunities, outlook, requirements, sources, stats, targets)

settings = get_settings()

app = FastAPI(title="Ziventra Job Intelligence API", version="0.1.0")

app.add_exception_handler(OperationFailure, storage_errors.handle)  # database full: 503, not 500 (3 Dec)


@app.middleware("http")
async def _clear_cache_after_saves(request, call_next):
    """A successful change clears the heavy pages' cache (app/cache.py), so nobody sees numbers from before it."""
    response = await call_next(request)
    if request.method not in ("GET", "HEAD", "OPTIONS") and response.status_code < 400:
        from app import cache

        cache.clear()
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,  # the sign-in cookie
    allow_methods=["*"],
    allow_headers=["*"],
)

signed_in = [Depends(auth.require_user)]  # every data route needs a signed-in user
admin_only = [Depends(auth.require_admin)]  # sources, the Fetch action and ATS boards: admins only
app.include_router(auth.router)
app.include_router(jobs.router, dependencies=signed_in)
app.include_router(stats.router, dependencies=signed_in)
app.include_router(sources.router, dependencies=admin_only)
app.include_router(ats.router, dependencies=admin_only)
app.include_router(targets.router, dependencies=signed_in)
app.include_router(events.router, dependencies=signed_in)
app.include_router(intel.router, dependencies=signed_in)  # Agent 2 read-only API
app.include_router(contacts.router, dependencies=signed_in)  # vendor contacts: users and admins
app.include_router(opportunities.router, dependencies=signed_in)  # Agent 4 queue (status: see the route)
app.include_router(outlook.router, dependencies=signed_in)  # Agent 5 demand outlook (read only)
app.include_router(command_center.router, dependencies=signed_in)  # plan section 9: the overview page (read only)
app.include_router(forecast_offers.router, dependencies=signed_in)  # Agent 5: offers forecast, pipeline gap
app.include_router(requirements.router, dependencies=signed_in)  # buyer-confirmed requirements (confirm: admins)
app.include_router(admin.router)  # admins only (require_admin)
app.include_router(agents.router)  # admins only: agents health (plan section 8)
app.include_router(companies.router)  # admins only: one company under different names
app.include_router(notifications.router)  # admins only: the bell
app.include_router(intel_reports.router)  # admins only: Agent 2 weekly reports page


@app.on_event("startup")
def _start_scheduler() -> None:
    from app.ingest.service import mark_interrupted_runs
    from app.scheduler import start_scheduler

    mark_interrupted_runs()  # a run cut off by a restart would show "Running" for ever
    start_scheduler()


@app.on_event("shutdown")
def _stop_scheduler() -> None:
    from app.scheduler import stop_scheduler

    stop_scheduler()


@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "ok"}
