"""Choices shared between logistics and field_data.

A module without model imports, so field_data.models can use the custody
status on Sample and CoreSection without importing logistics.models, which
refers back to field_data.
"""

UNKNOWN = "unknown"
IN_STORAGE = "in_storage"
AT_EXTERNAL = "at_external"
RETURNED_TO_OWNER = "returned_to_owner"
CONSUMED = "consumed"
DISPOSED = "disposed"
SPLIT = "split"

CUSTODY_STATUS_CHOICES = [
    (UNKNOWN, "Unknown"),
    (IN_STORAGE, "In storage"),
    (AT_EXTERNAL, "At an external organisation"),
    (RETURNED_TO_OWNER, "Returned to owner"),
    (CONSUMED, "Consumed"),
    (DISPOSED, "Disposed"),
    (SPLIT, "Split into halves"),
]

# After these, further events need a reason in the note (#360).
FINAL_STATUSES = frozenset({CONSUMED, DISPOSED, SPLIT})
