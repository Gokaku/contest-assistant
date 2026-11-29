import json
import os

OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")


def load():
    """Liest die Add-on-Optionen bei jedem Aufruf neu (Änderungen greifen nach Neustart)."""
    try:
        with open(OPTIONS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
