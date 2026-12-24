"""Actions on the owner's own data that need a new authenticator code each time.

The reasons are in docs/adr/0022-export-and-deletion.md.
"""

from datetime import timedelta
from enum import StrEnum


class Action(StrEnum):
    EXPORT = "export"
    # Withdraw consent for one bank connection.
    DISCONNECT = "disconnect"
    # Delete the owner and everything that belongs to them.
    DELETE = "delete"


# How long the owner has to enter the code and finish the action.
CONFIRM_WITHIN = timedelta(minutes=5)
