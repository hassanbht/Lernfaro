"""Offline quality evaluation for AI question drafting.

A versioned synthetic corpus (``corpus.v1.json``), automated critical checks
and reviewer signals (``checks``), the rubric and thresholds (``rubric``),
reviewer scorecards (``scorecard``) and a runner/CLI (``runner``,
``__main__``). The harness never reads learner data and never enables a
provider: its ``approved`` mode only uses a generator the provider gate in
:mod:`deeptutor.learning.question_drafting` already returns. Guide:
``docs-for-user/AI_QUESTION_DRAFTING_EVALUATION.md``.
"""
