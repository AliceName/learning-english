"""Paginate the locked set of learner-facing feedback. Never change the operating point."""
from guided_feedback import prioritize


def feedback_groups(items):
    # One focus per sentence. Keep the first group identical to the original pilot.
    remaining = [item for item in items if item is not None]
    groups = []
    while remaining:
        page = prioritize(remaining)
        groups.append(page)
        seen = {item.index for item in page}
        remaining = [item for item in remaining if item.index not in seen]
    return groups
