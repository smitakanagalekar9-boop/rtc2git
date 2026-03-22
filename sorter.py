import logging

logger = logging.getLogger(__name__)


def tosortedlist(historywithchangeentryobject):
    """
    Given a dict mapping component → [ChangeEntry, ...] (already in component-history order),
    merge all component histories into a single chronologically ordered list.

    Strategy: interleave by date, preserving within-component order via an index pointer
    per component queue.
    """
    from collections import deque

    queues = {comp: deque(entries) for comp, entries in historywithchangeentryobject.items() if entries}
    result = []

    while queues:
        # Pick the component whose next changeset has the earliest date
        earliest_comp = min(queues, key=lambda c: queues[c][0].date)
        result.append(queues[earliest_comp].popleft())
        if not queues[earliest_comp]:
            del queues[earliest_comp]

    logger.info("Sorted %d changesets across %d components", len(result), len(historywithchangeentryobject))
    return result
