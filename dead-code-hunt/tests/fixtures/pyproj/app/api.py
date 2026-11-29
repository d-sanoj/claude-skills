"""Tiny FastAPI-style service used by the dead-code-hunt tests.

Every finding in tests/fixtures/vulture-pyproj-run1.txt is defined
here (or in the sibling modules), with a known verdict.
"""
from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health():
    return {"ok": True}


def dead_endpoint_helper():
    return 1
