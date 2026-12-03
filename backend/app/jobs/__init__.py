"""Job allowlist. A job type that is not listed here cannot be submitted (deny by default)."""

from .pipeline import JOB_DESCRIPTION, JOB_FIELDS, STEP_COST_UNITS

JOB_TYPES = {
    "pipeline": {
        "description": JOB_DESCRIPTION,
        "cost_per_step_units": STEP_COST_UNITS,
        "fields": JOB_FIELDS,
    }
}
