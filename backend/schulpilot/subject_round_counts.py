"""Parent round sizes by stable subject ID, never by a mutable text label."""

from .schemas import Preferences


def for_subject(child, subject_id, default):
    """Read a validated count; unassigned subjects preserve the former default."""
    counts = Preferences(**(child.preferences or {})).subject_question_counts
    return counts.get(subject_id, default) if subject_id else default
