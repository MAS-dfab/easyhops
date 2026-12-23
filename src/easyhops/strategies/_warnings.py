from __future__ import annotations

import warnings


class MachiningWarning(UserWarning):
    """A strategy made its machinings but they fall short of the processing, as ``message`` explains.

    Not an error: the machinings are still returned. ``code`` names the kind of shortfall, so a plan
    can record that the user accepted it (``"partial_cut"``: a cut that does not reach full depth).
    """

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def warn(code: str, message: str) -> None:
    """Report a `MachiningWarning` from the strategy calling this."""
    warnings.warn(MachiningWarning(code, message), stacklevel=3)
