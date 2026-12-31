"""Web API for the company-intelligence agent."""

import asyncio
import logging
import os
import secrets
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.diagnostics import check_browser
from app.service import NotConfigured, Service, TooSoon, build_service

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

DASHBOARD = Path(__file__).parent.parent / "dashboard"

app = FastAPI(title="Company Intelligence Agent", version="0.1.0")
# The dashboard also lives on GitHub Pages. The API uses no cookies, so any origin is safe.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])

SettingsDep = Annotated[Settings, Depends(get_settings)]
_service: Service | None = None
_service_lock = asyncio.Lock()


async def get_service(settings: SettingsDep) -> Service:
    """Connect on first use, so the app still starts if the database or Sheet is down."""
    global _service
    async with _service_lock:
        if _service is None:
            try:
                _service = await asyncio.to_thread(build_service, settings)
            except NotConfigured as error:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
            except Exception as error:
                logger.exception("Could not connect")
                detail = f"Could not connect to the database or Sheet ({type(error).__name__})"
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail) from error
        return _service


ServiceDep = Annotated[Service, Depends(get_service)]


@app.get("/health")
async def health() -> dict:
    # Render sets this, which shows which commit is live
    return {"status": "ok", "version": os.getenv("RENDER_GIT_COMMIT", "local")[:7]}


@app.post("/api/run", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    service: ServiceDep,
    settings: SettingsDep,
    trigger: Literal["button", "sheet", "schedule"] = "button",
    authorization: Annotated[str, Header()] = "",
) -> dict:
    """Start a run now. Open to everyone but rate-limited; a token skips the limit."""
    expected = f"Bearer {settings.pipeline_token.get_secret_value()}"
    trusted = secrets.compare_digest(authorization.encode(), expected.encode())
    if authorization and not trusted:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong token")
    try:
        return await service.start(trigger, trusted)
    except TooSoon as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "A run just finished. Try again in a few seconds.",
            headers={"Retry-After": "10"},
        ) from error


@app.get("/api/runs/{run_id}")
def get_run(run_id: int, service: ServiceDep) -> dict:
    if run := service.get_run(run_id):
        return run
    raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run")


@app.get("/api/companies")
def list_companies(service: ServiceDep) -> list[dict]:
    return service.list_companies()


@app.get("/api/companies/{company_id}")
def get_company(company_id: int, service: ServiceDep) -> dict:
    if company := service.get_company(company_id):
        return company
    raise HTTPException(status.HTTP_404_NOT_FOUND, "No such company")


@app.get("/api/diagnostics/browser")
async def browser_diagnostics(response: Response, settings: SettingsDep) -> dict:
    result = await check_browser(settings.browser_timeout_seconds)
    if not result["ok"]:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


app.mount("/", StaticFiles(directory=DASHBOARD, html=True), name="dashboard")
