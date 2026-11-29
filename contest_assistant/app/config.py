import json
import os

OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")


def options():
    """The add-on options from the Configuration tab."""
    try:
        with open(OPTIONS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _merge(a, b):
    out = []
    for v in (a or []) + (b or []):
        v = (v or "").strip()
        if v and v.lower() not in {o.lower() for o in out}:
            out.append(v)
    return out


def load():
    """Options merged with feeds and blocked words added in the UI."""
    import store  # local import: store must not depend on config

    cfg = options()
    cfg["feeds"] = _merge(cfg.get("feeds"), store.get_setting("feeds", []))
    cfg["blocked_words"] = _merge(cfg.get("blocked_words"), store.get_setting("blocked_words", []))
    return cfg
