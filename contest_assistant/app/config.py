import json
import os

OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")


def load():
    """Reads the add-on options on every call (changes apply after a restart)."""
    try:
        with open(OPTIONS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
