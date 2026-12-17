"""FindMyFlipper Gateway FastAPI server."""
from __future__ import annotations
import hmac
import logging
import os
import signal
import sys
import threading
import time

if sys.platform == "darwin":
    import truststore

    truststore.inject_into_ssl()

from pathlib import Path
from typing import Optional
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from .key_parser import KeyParser
from .decryptor import Decryptor
from .models import FindMyKeyModel
from .storage import ReportStorage, AuthStorage
from .auth import AuthManager
from .reports import ReportFetcher, AuthRequiredError
from .anisette import ensure_anisette_server, get_anisette_status
from .key_generator import generate_keys_content
from . import native_apple, platform_bridge

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="FindMyFlipper Gateway", version="1.0.0")

_local_token = os.environ.get("FINDMYFLIPPER_LOCAL_TOKEN")


@app.middleware("http")
async def authenticate_app(request: Request, call_next):
    supplied = request.headers.get("X-FindMyFlipper-Token", "").encode()
    if _local_token and not hmac.compare_digest(supplied, _local_token.encode()):
        return JSONResponse({"error": "Local app access required."}, status_code=403)
    return await call_next(request)


# Initialize singletons
_auth_storage = AuthStorage()
_report_storage = ReportStorage()
_auth_manager = AuthManager(_auth_storage)
_report_fetcher = ReportFetcher(_auth_manager, _report_storage)
_key_parser = KeyParser()

# --- Request models ---
class KeysValidateRequest(BaseModel):
    raw_content: str

class ReportsRequest(BaseModel):
    hashed_adv_key_base64: str
    private_key_base64: str
    hours: int = 24

class AuthConnectRequest(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    second_factor: str = "trusted_device"
    code: Optional[str] = None

class StartAnisetteRequest(BaseModel):
    install_if_missing: bool = False

class FlipperKeyRequest(BaseModel):
    filename: str

class FlipperKeyWriteRequest(BaseModel):
    filename: str
    raw_content: str

class FlipperKeyVerifyRequest(BaseModel):
    hashed_adv_key_base64: str

# --- Endpoints ---
@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}

@app.post("/keys/validate")
async def validate_keys(body: KeysValidateRequest):
    is_valid, errors, parsed_fields = _key_parser.validate(body.raw_content)
    # Return only non-secret parsed fields
    safe_fields = {k: v for k, v in parsed_fields.items()
                   if k not in ("private_key_base64", "private_key_hex")}
    return {"valid": is_valid, "errors": errors, "parsedFields": safe_fields}

@app.post("/reports/decrypted")
async def get_decrypted_reports(body: ReportsRequest):
    try:
        reports = await run_in_threadpool(
            _report_fetcher.fetch_and_decrypt,
            body.hashed_adv_key_base64,
            body.private_key_base64,
            body.hours,
        )
        return {
            "ok": True,
            "reports": reports,
            "foundKeys": _report_fetcher.last_found_keys,
            "missingKeys": _report_fetcher.last_missing_keys,
            "message": None if reports else "No reports yet. Your Flipper may not have been seen by nearby Apple devices."
        }
    except AuthRequiredError as e:
        return {"ok": False, "reports": [], "error": str(e)}
    except Exception as e:
        logger.error("Unexpected error in /reports/decrypted: %s", e)
        return {"ok": False, "reports": [], "error": str(e)}

@app.post("/reports/refresh")
async def refresh_reports(body: ReportsRequest):
    try:
        reports = await run_in_threadpool(
            _report_fetcher.fetch_and_decrypt,
            body.hashed_adv_key_base64,
            body.private_key_base64,
            body.hours,
        )
        return {
            "ok": True,
            "reports": reports,
            "foundKeys": _report_fetcher.last_found_keys,
            "missingKeys": _report_fetcher.last_missing_keys,
        }
    except AuthRequiredError as e:
        return {"ok": False, "reports": [], "error": str(e)}
    except Exception as e:
        logger.error("Unexpected error in /reports/refresh: %s", e)
        return {"ok": False, "reports": [], "error": str(e)}

@app.get("/reports/latest")
async def get_latest_reports(hashed_adv_key_base64: str):
    reports = _report_storage.load_reports(hashed_adv_key_base64)
    return {"ok": True, "reports": reports}

@app.post("/auth/status")
async def auth_status():
    return _auth_manager.get_status()

@app.post("/auth/connect")
async def auth_connect(body: Optional[AuthConnectRequest] = None):
    request = body or AuthConnectRequest()
    return await run_in_threadpool(
        _auth_manager.connect,
        username=request.username,
        password=request.password,
        second_factor=request.second_factor,
        code=request.code,
    )

@app.post("/auth/refresh")
async def auth_refresh():
    return await run_in_threadpool(_auth_manager.refresh)

@app.post("/keys/generate")
async def generate_keys():
    try:
        return {"ok": True, "raw_content": generate_keys_content()}
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}

@app.post("/auth/start-anisette")
async def start_anisette(body: Optional[StartAnisetteRequest] = None):
    if native_apple.uses_native_headers():
        try:
            await run_in_threadpool(native_apple.device_headers)
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "runtime": "macOS", "message": "Connecting directly to Apple…"}
    request = body or StartAnisetteRequest()
    result = await run_in_threadpool(
        ensure_anisette_server,
        install_if_missing=request.install_if_missing,
    )
    return result.as_dict()


@app.get("/auth/anisette-status")
async def anisette_status():
    return await run_in_threadpool(get_anisette_status)


async def _desktop_call(function, *args):
    try:
        return await run_in_threadpool(function, *args)
    except (RuntimeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/desktop/flipper/status")
async def flipper_status():
    return await _desktop_call(platform_bridge.status)


@app.get("/desktop/flipper/keys")
async def flipper_keys():
    return await _desktop_call(platform_bridge.list_keys)


@app.post("/desktop/flipper/keys/import")
async def flipper_key_import(body: FlipperKeyRequest):
    return await _desktop_call(platform_bridge.import_key, body.filename)


@app.post("/desktop/flipper/keys/write")
async def flipper_key_write(body: FlipperKeyWriteRequest):
    return await _desktop_call(
        platform_bridge.write_key, body.filename, body.raw_content
    )


@app.post("/desktop/flipper/keys/verify")
async def flipper_key_verify(body: FlipperKeyVerifyRequest):
    return await _desktop_call(
        platform_bridge.verify_hashed_adv_key, body.hashed_adv_key_base64
    )

def _watch_companion(expected_pid: int) -> None:
    # Stop the private service if the app was force-quit or crashed.
    while os.getppid() == expected_pid:
        time.sleep(1)
    os.kill(os.getpid(), signal.SIGTERM)


if __name__ == "__main__":
    parent_pid = os.environ.get("FINDMYFLIPPER_PARENT_PID")
    if parent_pid:
        threading.Thread(target=_watch_companion, args=(int(parent_pid),), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("FINDMYFLIPPER_PORT", "8765")))
