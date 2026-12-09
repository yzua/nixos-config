"""Shared failure vocabulary for pi-re helpers; host mode, not a sandbox."""


class LabError(Exception):
    """A blocked owned-resource operation; `timeout` selects the deadline exit path."""

    def __init__(self, message, timeout=False):
        super().__init__(message)
        self.timeout = timeout
