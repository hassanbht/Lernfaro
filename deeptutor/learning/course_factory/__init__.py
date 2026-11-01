"""Source-grounded course generation (the AI Course Factory vertical slice).

A learner picks one PDF they may already read; the factory pins its digest,
proposes an outline from its pages, drafts one lesson per module, and stops.
Nothing becomes learner-visible until the owner approves each lesson and
publishes an approved revision, and nothing is published unless every citation
still matches the stored source.

Deliberately absent: a second question bank, a grading or mastery authority, a
review scheduler, a second extractor and a second source registry. Assessments
remain the existing Question Drafting + Adaptive Practice systems.
"""

from __future__ import annotations

from deeptutor.learning.course_factory import generator, models, service, sources
from deeptutor.learning.course_factory.store import CourseStore

__all__ = ["CourseStore", "generator", "models", "service", "sources"]
