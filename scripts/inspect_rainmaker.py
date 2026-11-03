#!/usr/bin/env python3
"""Read RainMaker data and export a sanitized diagnostic report (stdlib only)."""

import argparse
import ipaddress
import json
import os
import re
import sys
from datetime import datetime
from datetime import timezone
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import build_opener
from urllib.request import HTTPRedirectHandler
from urllib.request import Request

BASE_URL = "https://api.rainmaker.espressif.com/v1/"


class NoRedirect(HTTPRedirectHandler):
    """Never forward credentials or tokens to a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(path, token=None, payload=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = token
    request = Request(
        BASE_URL + path,
        headers=headers,
        data=json.dumps(payload).encode() if payload is not None else None,
        method="POST" if payload is not None else "GET",
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        # Response bodies and URLs may contain credentials or node identifiers.
        raise RuntimeError(f"RainMaker returned HTTP {exc.code}.") from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("RainMaker connection failed or timed out.") from None
    except (ValueError, UnicodeError):
        raise RuntimeError("RainMaker returned invalid JSON.") from None


def sanitize(value, replacements, key=""):
    """Keep parameter schemas/values, redact common identifying/secret fields."""
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    private = (
        "password",
        "token",
        "secret",
        "credential",
        "certificate",
        "privatekey",
        "publickey",
        "username",
        "email",
        "ssid",
        "bssid",
        "macaddress",
        "serial",
        "latitude",
        "longitude",
        "location",
    )
    if (
        any(part in normalized for part in private)
        or normalized
        in {
            "ip",
            "ipaddress",
            "mac",
            "pop",
            "proof",
            "authorization",
            "userid",
            "userids",
            "user",
            "users",
            "url",
            "localcontrol",
        }
        or key == "Name"
    ):
        return "<redacted>"
    if isinstance(value, dict):
        return {
            replacements.get(str(k), str(k)): sanitize(v, replacements, str(k))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item, replacements, key) for item in value]
    if isinstance(value, str):
        if value in replacements:
            return replacements[value]
        try:
            ipaddress.ip_address(value)
            return "<ip-redacted>"
        except ValueError:
            pass
        for original, replacement in replacements.items():
            if original:
                value = value.replace(original, replacement)
        value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "<email-redacted>", value)
        value = re.sub(
            r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", "<mac-redacted>", value
        )
        value = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<ip-redacted>", value)
        # Config/schedule parameters can themselves contain JSON strings.
        if value.lstrip().startswith(("{", "[")):
            try:
                return json.dumps(
                    sanitize(json.loads(value), replacements), ensure_ascii=False
                )
            except ValueError:
                pass
        return value
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="New JSON file; existing files are never overwritten.",
    )
    args = parser.parse_args()
    output = args.output or Path.home() / (
        "rainmaker-diagnostics-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json"
    )
    if output.exists():
        raise RuntimeError("Output file already exists; choose another path.")

    print("Reading RainMaker: login followed by GET requests only; no device commands.")
    email = input("Zehnder account email: ").strip()
    password = getpass("Password (hidden): ")
    login = request_json("login2", payload={"user_name": email, "password": password})
    del password
    if not isinstance(login, dict) or login.get("status") != "success":
        raise RuntimeError("Login failed. Check your Zehnder app credentials.")
    token = next(
        (
            login[k]
            for k in ("accesstoken", "access_token", "idtoken", "id_token", "token")
            if login.get(k)
        ),
        None,
    )
    if not token:
        raise RuntimeError("Login succeeded but no token was returned.")
    replacements = {email: "<email-redacted>"}
    for k, v in login.items():
        if "token" in k.lower() and isinstance(v, str):
            replacements[v] = "<token-redacted>"
    del login

    nodes = request_json("user/nodes?node_details=true", token)
    if not isinstance(nodes, dict) or not isinstance(nodes.get("node_details"), list):
        raise RuntimeError("Unexpected node_details format; no report saved.")
    details = nodes["node_details"]
    report = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "note": "Cloud snapshot: values may predate capture. Identifiers are anonymized.",
        "nodes_response": nodes,
        "individual_requests": [],
    }
    print(
        f"Received {len(details)} nodes. Reading separate configuration and parameters."
    )
    for i, node in enumerate(details, 1):
        node_id = node.get("id") or node.get("node_id")
        if not node_id:
            continue
        replacements[str(node_id)] = f"node_{i}"
        node_params = node.get("params", {})
        if isinstance(node_params, dict):
            for params in node_params.values():
                if isinstance(params, dict) and isinstance(params.get("Name"), str):
                    replacements[params["Name"]] = f"device_{i}"
        item = {"node_id": node_id}
        for endpoint in ("config", "params"):
            try:
                item[endpoint] = request_json(
                    f"user/nodes/{endpoint}?" + urlencode({"nodeid": node_id}), token
                )
            except RuntimeError as exc:
                item[endpoint + "_error"] = str(exc)
                print(f"Node {i}, {endpoint}: {exc}")
        report["individual_requests"].append(item)
    sanitized = sanitize(report, replacements)
    # Restrict access on POSIX and never overwrite an existing report.
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(sanitized, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"Report saved: {output}")
    print(
        "Review the JSON before sharing: proprietary fields may contain personal data."
    )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nOperation cancelled.", file=sys.stderr)
        sys.exit(130)
