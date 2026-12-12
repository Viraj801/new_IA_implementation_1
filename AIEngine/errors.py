"""Errors shared by modules that should not load each other."""


class ModelError(Exception):
    """A model problem, worded so it can be shown to the admin."""
