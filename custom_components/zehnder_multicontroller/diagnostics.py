"""Sanitized RainMaker diagnostics without credentials or node identifiers."""

import json
import re

from .const import DOMAIN


def redact_nodes(raw):
    """Redact identifiers in keys and values, including nested JSON strings."""
    aliases = {}
    for index, node in enumerate(raw.get("node_details", []), 1):
        for key in ("id", "node_id"):
            if node.get(key):
                aliases[str(node[key])] = f"node_{index}"
        for params in node.get("params", {}).values():
            if isinstance(params, dict):
                for key in ("Name", "ip"):
                    if isinstance(params.get(key), str) and params[key]:
                        aliases[params[key]] = "<redacted>"

    def clean(value, key=""):
        normalized = re.sub(r"[^a-z0-9]", "", key.lower())
        if (
            key == "Name"
            or normalized
            in {
                "ip",
                "ipaddress",
                "mac",
                "pop",
                "userid",
                "user",
                "users",
                "url",
                "localcontrol",
                "mappingtimestamp",
            }
            or any(
                part in normalized
                for part in (
                    "password",
                    "token",
                    "secret",
                    "credential",
                    "certificate",
                    "privatekey",
                    "username",
                    "email",
                    "ssid",
                    "serial",
                    "location",
                    "latitude",
                    "longitude",
                )
            )
        ):
            return "<redacted>"
        if isinstance(value, dict):
            return {aliases.get(k, k): clean(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v, key) for v in value]
        if isinstance(value, str):
            for original, replacement in aliases.items():
                value = value.replace(original, replacement)
            value = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<redacted>", value)
            value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "<redacted>", value)
            if value.lstrip().startswith(("{", "[")):
                try:
                    return json.dumps(clean(json.loads(value)))
                except ValueError:
                    pass
        return value

    return clean(raw)


async def async_get_config_entry_diagnostics(hass, entry):
    """Return the last cloud snapshot; never include config-entry credentials."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    return {
        "cloud_update_success": coordinator.last_update_success,
        "nodes": redact_nodes(coordinator.raw_data),
    }
