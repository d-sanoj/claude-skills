"""Service layer for the test fixture."""
from app.models import Settings, Widget

settings = Settings()


def build():
    w = Widget(count=5)
    return {"label": w.label}


def describe():
    return settings.live_setting


def save_runs(records):
    return len(records)


def unused_function():
    return 0


def legacy_hook():
    return 1


def call_legacy_dynamically(w):
    # The only reference to legacy_hook is a dynamic string.
    return getattr(w, "legacy_hook")
