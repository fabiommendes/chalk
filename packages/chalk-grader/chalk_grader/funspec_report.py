"""
Report of the funspec profile: the values the functions of an answer returned,
judged here with the frozen cases of the template, which the sandbox hides.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import funspec

from . import disqualification as dq
from .graded import Graded
from .profiles import PrepareError, TestKey, score_results
from .result_extractor import MAX_RESULT_SIZE
from .runners.funspec_runner import QuestionError, load_question
from .scoring import Scorer

__all__ = ["FunspecQuestion"]


@dataclass(frozen=True)
class FunspecQuestion:
    """
    The spec of a question. Each line with a case is a test.
    """

    spec: funspec.Spec
    frozen: funspec.FrozenCases

    @classmethod
    def load(cls, template: Path, tests: Sequence[str]) -> FunspecQuestion:
        """
        Raises:
            PrepareError: the files are missing or malformed.
        """
        try:
            return cls(*load_question([template / name for name in tests]))
        except QuestionError as e:
            raise PrepareError(str(e)) from None

    def results(self, src: str) -> dict[TestKey, str | None]:
        """
        Outcome of each case in a report: None when it passed, or why not.

        Raises:
            ValueError: the report is malformed.
        """
        try:
            data = json.loads(src)
            error, answers = data["load_error"], funspec.answers_from_json(data["answers"])
            if error is None:
                verdicts = funspec.judge(self.spec, self.frozen, answers)
            else:
                verdicts = funspec.build_failure(self.spec, str(error))
        except (KeyError, TypeError, RecursionError, funspec.JobError) as e:
            raise ValueError(str(e)) from None
        functions = {case.line: case.function for case in self.spec.cases}
        return {
            ("funspec", f"{functions[v.line]} (line {v.line})"): (
                None if v.failure is None else str(v.failure)
            )
            for v in verdicts
        }

    def read_report(
        self,
        path: Path,
        expected: Mapping[TestKey, str],
        extra: Sequence[str] = (),
        scorer: Scorer | None = None,
    ) -> Graded:
        """
        Score a report. The JUnit reports of the services in extra count as
        part of it.
        """
        if path.stat().st_size > MAX_RESULT_SIZE:
            return Graded(dq.Error(), feedback="Test report is too large.")
        try:
            results = self.results(path.read_text(errors="replace"))
        except ValueError as e:
            return Graded(dq.Error(), feedback=f"Invalid funspec report: {e}")
        return score_results(expected, results, [], extra, scorer)
