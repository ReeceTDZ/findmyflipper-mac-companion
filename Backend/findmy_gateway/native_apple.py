"""Read the current Mac's authentication headers without a network service."""

import json
import platform
import plistlib
import subprocess
import sys
from functools import cache
from pathlib import Path

_HELPER = Path(__file__).resolve().parents[1] / "native-apple-auth"


def uses_native_headers() -> bool:
    return sys.platform == "darwin" and _HELPER.is_file()


def device_headers() -> dict[str, str]:
    try:
        proc = subprocess.run(
            [str(_HELPER)], capture_output=True, timeout=12, check=True
        )
        headers = json.loads(proc.stdout)
        if not isinstance(headers, dict) or not all(
            isinstance(headers.get(name), str) and headers[name]
            for name in ("X-Apple-I-MD", "X-Apple-I-MD-M", "X-Mme-Client-Info")
        ):
            raise ValueError("Incomplete Apple device headers")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError("macOS could not provide its Apple device authentication headers.") from exc
    return headers


@cache
def mac_network_version() -> str:
    info = Path("/System/Library/Frameworks/CFNetwork.framework/Resources/Info.plist")
    with info.open("rb") as stream:
        version = plistlib.load(stream)["CFBundleVersion"]
    return f"CFNetwork/{version} Darwin/{platform.release()}"
