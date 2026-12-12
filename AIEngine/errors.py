"""Errors shared by modules that should not load each other."""


class ModelError(Exception):
    """A model problem, worded so it can be shown to the admin."""


class ReadError(Exception):
    """A file problem, worded so it can be shown to the admin."""


class VoiceError(Exception):
    """A recording or voice problem, worded so it can be shown to the person."""


class BackupError(Exception):
    """A backup or restore problem, worded so it can be shown to the admin."""
