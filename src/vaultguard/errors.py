"""Errors that can safely be reported by the command-line interface."""


class VaultError(Exception):
    """An actionable error, safe to show without a traceback."""
