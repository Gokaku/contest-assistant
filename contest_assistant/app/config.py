import json
import os
import re

OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")


def normalize_date(v):
    """Accepts 2000-09-17 and 17.09.2000, returns 2000-09-17."""
    v = (v or "").strip()
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", v)
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else v


def options():
    """The add-on options from the Configuration tab."""
    try:
        with open(os.environ.get("OPTIONS_PATH", OPTIONS_PATH), encoding="utf-8") as f:
            cfg = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    if cfg.get("birth_date"):
        cfg["birth_date"] = normalize_date(cfg["birth_date"])
    return cfg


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
