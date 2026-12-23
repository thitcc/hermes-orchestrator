# ruff: noqa: N999 -- Hermes plugin IDs are kebab-case.
"""Unified desktop + agent package."""


def register(ctx):
    from .engine.plugin import attach

    attach(ctx)
