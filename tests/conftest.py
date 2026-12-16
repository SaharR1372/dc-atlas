"""
Shared fixtures. Two guards apply to every test:

- no real model calls: the claude / codex wrappers and subprocess launches of those CLIs raise;
- no network: requests.get / Session.request raise.

Tests that exercise the pipeline stub the calls they need.
"""
from __future__ import annotations

import subprocess

import pytest
import requests


@pytest.fixture(autouse=True)
def no_models_no_network(monkeypatch):
    from pipeline import llm_cli

    def refuse_model(*a, **k):
        raise AssertionError("a test tried to call a real model CLI; stub it")

    def refuse_net(*a, **k):
        raise AssertionError("a test tried to use the network; stub it")

    monkeypatch.setattr(llm_cli, "claude_json", refuse_model)
    monkeypatch.setattr(llm_cli, "codex_json", refuse_model)
    monkeypatch.setattr(requests, "get", refuse_net)
    monkeypatch.setattr(requests.Session, "request", refuse_net)

    real_run = subprocess.run

    def guarded_run(cmd, *a, **k):
        exe = str(cmd[0] if isinstance(cmd, (list, tuple)) else cmd).split()[0]
        if exe.endswith("claude") or exe.endswith("codex"):
            raise AssertionError("a test tried to launch a model CLI")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", guarded_run)
