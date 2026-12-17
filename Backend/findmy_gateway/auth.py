"""Apple Find My authentication manager.

This module wraps the original FindMyFlipper-compatible
``cores.pypush_gsa_icloud`` flow without using terminal prompts. The backend
stores only the returned DSID/searchParty token pair, never the Apple ID
password supplied for sign-in.
"""
from __future__ import annotations

import base64
import importlib
import logging
import sys
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from pathlib import Path
from types import ModuleType
from typing import Optional

from .native_apple import mac_network_version, uses_native_headers
from .storage import AuthStorage

logger = logging.getLogger(__name__)

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
VENDOR_CORES_CANDIDATES = (
    Path(__file__).parent / "vendor" / "cores",
)
VENDOR_MISSING_ERROR = (
    "Bundled FindMyFlipper auth core is missing from Backend/findmy_gateway/vendor/cores."
)


@dataclass
class PendingSignIn:
    username: str
    password: str
    method: str
    dsid: str
    token: str
    expires_at: float


class TwoFactorCodeRequired(RuntimeError):
    """Raised when the original auth flow prompts for a 2FA code."""


def _vendor_cores_path() -> Optional[Path]:
    return next((path for path in VENDOR_CORES_CANDIDATES if path.exists()), None)


class AuthManager:
    def __init__(self, storage: AuthStorage):
        self._storage = storage
        self._pending_second_factor: Optional[PendingSignIn] = None
        self._connect_lock = Lock()

    def get_status(self) -> dict:
        auth = self._storage.load_auth()
        if self._is_valid_auth(auth):
            return {
                "connected": True,
                "account_identifier": auth.get("account_identifier"),
                "error": None,
            }
        return {"connected": False, "account_identifier": None, "error": None}

    def connect(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        second_factor: str = "trusted_device",
        code: Optional[str] = None,
    ) -> dict:
        with self._connect_lock:
            return self._connect(username, password, second_factor, code)

    def _connect(self, username, password, second_factor, code) -> dict:
        pending = self._pending_second_factor
        self._pending_second_factor = None
        if code:
            if pending is None or monotonic() > pending.expires_at:
                return {
                    "ok": False,
                    "requires_credentials": True,
                    "error": "The verification request expired. Start Apple sign-in again.",
                }
            username, password, second_factor = pending.username, pending.password, pending.method
        elif not username and not password:
            existing = self._storage.load_auth()
            if self._is_valid_auth(existing):
                return {"ok": True, "account_identifier": existing.get("account_identifier")}

        if not username or not password:
            return {
                "ok": False,
                "requires_credentials": True,
                "error": "Apple ID and password are required to connect Apple access.",
            }

        vendor_cores_path = _vendor_cores_path()
        if vendor_cores_path is None:
            return {"ok": False, "error": VENDOR_MISSING_ERROR}

        try:
            module = self._load_pypush_module(vendor_cores_path)

            def request_challenge(dsid: str, token: str) -> None:
                trigger = (self._trigger_sms_second_factor if second_factor == "sms"
                           else self._trigger_trusted_second_factor)
                trigger(module, dsid, token)
                self._pending_second_factor = PendingSignIn(
                    username, password, second_factor, dsid, token, monotonic() + 300
                )
                raise TwoFactorCodeRequired()

            if code:
                validate = (self._validate_sms_second_factor if second_factor == "sms"
                            else self._validate_trusted_second_factor)
                try:
                    validate(module, pending.dsid, pending.token, code)
                except RuntimeError as exc:
                    self._pending_second_factor = pending
                    return {"ok": False, "requires_2fa": True, "error": self._friendly_error(exc)}

            mobileme = module.icloud_login_mobileme(
                username=username,
                password=password,
                second_factor=second_factor,
                on_challenge=request_challenge,
            )
            auth_data = self._auth_data_from_mobileme(username, mobileme)
            self._storage.save_auth(auth_data)
            return {"ok": True, "account_identifier": auth_data["account_identifier"]}
        except TwoFactorCodeRequired:
            return {
                "ok": False,
                "requires_2fa": True,
                "error": "Apple sent a two-factor code. Enter that code here to finish sign-in.",
            }
        except Exception as exc:
            logger.error("Apple access setup failed (%s)", type(exc).__name__)
            return {"ok": False, "error": self._friendly_error(exc)}

    def refresh(self) -> dict:
        if _vendor_cores_path() is None:
            return {"ok": False, "error": VENDOR_MISSING_ERROR}
        auth = self._storage.load_auth()
        if not self._is_valid_auth(auth):
            return {"ok": False, "error": "Not authenticated. Connect first."}
        return {"ok": True}

    def get_auth_pair(self) -> Optional[tuple[str, str]]:
        auth = self._storage.load_auth()
        if not self._is_valid_auth(auth):
            return None
        return str(auth["dsid"]), str(auth["searchPartyToken"])

    def get_auth_token(self) -> Optional[str]:
        pair = self.get_auth_pair()
        return pair[1] if pair else None

    def invalidate(self) -> None:
        """Discard an Apple token pair after the reports service rejects it."""
        self._storage.clear_auth()
        self._pending_second_factor = None

    @staticmethod
    def _is_valid_auth(auth: Optional[dict]) -> bool:
        return bool(
            isinstance(auth, dict)
            and auth.get("account_identifier")
            and auth.get("dsid")
            and auth.get("searchPartyToken")
        )

    @staticmethod
    def _load_pypush_module(vendor_cores_path: Path) -> ModuleType:
        vendor_parent = str(vendor_cores_path.parent)
        if vendor_parent not in sys.path:
            sys.path.insert(0, vendor_parent)
        return importlib.import_module("cores.pypush_gsa_icloud")

    @staticmethod
    def _second_factor_headers(module: ModuleType, dsid: str, idms_token: str) -> dict:
        identity_token = base64.b64encode((str(dsid) + ":" + str(idms_token)).encode()).decode()
        headers = {
            "Content-Type": "text/x-xml-plist",
            "User-Agent": "Xcode",
            "Accept": "text/x-xml-plist",
            "Accept-Language": "en-us",
            "X-Apple-Identity-Token": identity_token,
            "X-Apple-App-Info": "com.apple.gs.xcode.auth",
            "X-Xcode-Version": "11.2 (11B41)",
            "X-Mme-Client-Info": module.GSA_CLIENT_INFO,
        }
        headers.update(module.generate_anisette_headers())
        if uses_native_headers():
            headers["User-Agent"] = f"akd/1.0 {mac_network_version()}"
        return headers

    def _trigger_trusted_second_factor(self, module: ModuleType, dsid: str, idms_token: str) -> None:
        headers = self._second_factor_headers(module, dsid, idms_token)
        response = module.requests.get(
            "https://gsa.apple.com/auth/verify/trusteddevice",
            headers=headers,
            verify=True,
            timeout=10,
        )
        if not response.ok:
            raise RuntimeError("Apple did not accept the trusted-device verification request.")

    def _validate_trusted_second_factor(self, module: ModuleType, dsid: str, idms_token: str, code: str) -> None:
        headers = self._second_factor_headers(module, dsid, idms_token)
        headers["security-code"] = code.strip()
        response = module.requests.get(
            "https://gsa.apple.com/grandslam/GsService2/validate",
            headers=headers,
            verify=True,
            timeout=10,
        )
        if not response.ok:
            raise RuntimeError("Apple rejected the two-factor code. Check the latest code and try again.")

    def _trigger_sms_second_factor(self, module: ModuleType, dsid: str, idms_token: str) -> None:
        headers = self._second_factor_headers(module, dsid, idms_token)
        body = {"phoneNumber": {"id": 1}, "mode": "sms"}
        response = module.requests.put(
            "https://gsa.apple.com/auth/verify/phone/",
            json=body,
            headers=headers,
            verify=True,
            timeout=10,
        )
        if not response.ok:
            raise RuntimeError("Apple did not accept the SMS verification request.")

    def _validate_sms_second_factor(self, module: ModuleType, dsid: str, idms_token: str, code: str) -> None:
        headers = self._second_factor_headers(module, dsid, idms_token)
        body = {
            "phoneNumber": {"id": 1},
            "mode": "sms",
            "securityCode": {"code": code.strip()},
        }
        response = module.requests.post(
            "https://gsa.apple.com/auth/verify/phone/securitycode",
            json=body,
            headers=headers,
            verify=True,
            timeout=10,
        )
        if not response.ok:
            raise RuntimeError("Apple rejected the SMS two-factor code. Check the latest code and try again.")

    @staticmethod
    def _auth_data_from_mobileme(username: str, mobileme: dict) -> dict:
        try:
            return {
                "account_identifier": username,
                "dsid": str(mobileme["dsid"]),
                "searchPartyToken": mobileme["delegates"]["com.apple.mobileme"]["service-data"]["tokens"]["searchPartyToken"],
            }
        except Exception as exc:
            raise RuntimeError("Apple auth response did not include a Search Party token.") from exc

    @staticmethod
    def _friendly_error(exc: Exception) -> str:
        text = str(exc).strip()
        if not text:
            return "Apple authentication failed."
        if "AuthenticationError" in text:
            return "Apple authentication failed. Check your Apple ID, password, and two-factor code."
        return text
