from __future__ import annotations

import importlib
import pkgutil

import clogem
from clogem.context.frontend_detection import (
    detect_frontend_heavy_task,
    detect_frontend_task,
)
from clogem.services.pipeline import frontend_context_for_task


def test_detect_frontend_landing_page():
    assert detect_frontend_task("Build a landing page for a SaaS analytics product")


def test_detect_frontend_dashboard():
    assert detect_frontend_task("Create a dashboard UI for admin users with charts")


def test_detect_frontend_negative_api_only():
    assert not detect_frontend_task(
        "Add a REST API with PostgreSQL migrations and Docker only, no UI"
    )


def test_detect_frontend_heavy_tailwind():
    assert detect_frontend_heavy_task(
        "Build a dashboard UI using Tailwind CSS for admin users"
    )


def test_detect_frontend_heavy_requires_explicit_stack():
    assert not detect_frontend_heavy_task(
        "Build a landing page for a SaaS analytics product"
    )


def test_frontend_context_applies_rules_only_to_heavy_tasks():
    rules = "Use semantic HTML."
    heavy = frontend_context_for_task("Build a dashboard UI using Tailwind CSS", rules)
    assert heavy.frontend_detected is True
    assert heavy.frontend_heavy is True
    assert rules in heavy.rules_block
    assert "stitch" not in heavy.rules_block.lower()

    plain = frontend_context_for_task("Build a landing page for a SaaS analytics product", rules)
    assert plain.frontend_detected is True
    assert plain.frontend_heavy is False
    assert plain.rules_block == ""


def test_frontend_context_without_rules_file_adds_nothing():
    ctx = frontend_context_for_task("Build a dashboard UI using Tailwind CSS", "")
    assert ctx.frontend_heavy is True
    assert ctx.rules_block == ""


def test_stitch_is_gone():
    names = {m.name for m in pkgutil.walk_packages(clogem.__path__, "clogem.")}
    assert not any("stitch" in n for n in names)
    for mod in ("clogem.core.config", "clogem.services.contracts", "clogem.services.pipeline"):
        text = importlib.import_module(mod).__file__
        with open(text, encoding="utf-8") as f:
            assert "stitch" not in f.read().lower(), mod
