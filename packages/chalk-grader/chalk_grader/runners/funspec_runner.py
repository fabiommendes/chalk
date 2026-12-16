"""
Runner of the funspec profile: calls the functions of the answer with the
inputs of the cases and records what they return. Chalk compares the results
outside the sandbox, so the expected ones are never visible to the student's
program.

`toolchain`, `path`, `digest` and `export` run outside the sandbox, when the
question is prepared. `build` and `run` run inside it, and only see the job:
the signatures and the inputs.

The report is a JSON object: {"load_error": null, "answers": [...]}, with the
answers in the format of funspec.answers_to_json. load_error says why the
answer could not be loaded.
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import funspec

#: Files of a question, in a test directory of the template.
SPEC_SUFFIX = ".funspec"
CASES_SUFFIX = ".cases.json"

#: File of the box with the command that runs the driver.
COMMAND = "command.json"


class QuestionError(Exception):
    """
    The files of the question are missing or malformed.
    """


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        args.action(args)
    except (funspec.FunspecError, QuestionError) as e:
        print(e)
        return 1
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the functions of an answer.")
    commands = parser.add_subparsers(required=True)

    def command(name: str, action, *arguments: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=action.__doc__)
        for argument in arguments:
            sub.add_argument(argument, type=Path)
        sub.set_defaults(action=action)
        return sub

    command("toolchain", print_toolchain, "answer").add_argument("tests", nargs="+", type=Path)
    command("path", print_path, "answer")
    command("digest", print_digest).add_argument("tests", nargs="+", type=Path)
    command("export", export_job, "job").add_argument("tests", nargs="+", type=Path)
    command("build", build, "job", "box", "answer")
    command("run", run, "job", "box", "report").add_argument("--timeout", type=float, default=2.0)
    return parser.parse_args(argv)


#
# Question
#


def find_files(tests: list[Path]) -> tuple[Path, Path]:
    """
    The spec of the question and its frozen cases.
    """
    specs = [
        path
        for test in tests
        for path in (sorted(test.rglob(f"*{SPEC_SUFFIX}")) if test.is_dir() else [test])
        if path.suffix == SPEC_SUFFIX and path.is_file()
    ]
    if len(specs) != 1:
        raise QuestionError(f"expected one {SPEC_SUFFIX} file in the tests, found {len(specs)}")
    cases = specs[0].with_suffix(CASES_SUFFIX)
    if not cases.is_file():
        raise QuestionError(f"{cases.name} is missing: create it with `funspec freeze`")
    return specs[0], cases


def load_question(tests: list[Path]) -> tuple[funspec.Spec, funspec.FrozenCases]:
    """
    Raises:
        QuestionError: the files are missing or malformed.
    """
    spec_path, cases_path = find_files(tests)
    try:
        spec = funspec.parse(spec_path.read_text(encoding="utf-8"))
        data = json.loads(cases_path.read_text(encoding="utf-8"))
        return spec, funspec.FrozenCases.from_json(data, spec)
    except funspec.SpecError as e:
        raise QuestionError(f"{spec_path.name}: {e}") from None
    except (funspec.FrozenError, ValueError) as e:
        raise QuestionError(f"{cases_path.name}: {e}") from None


#
# Outside the sandbox
#


def print_toolchain(args: argparse.Namespace) -> None:
    """
    Print the paths the language needs to read, separated by colons.
    """
    adapter = adapter_of(args.answer)
    spec, _ = load_question(args.tests)
    for signature in spec.functions.values():
        fit = adapter.fit(signature)
        if fit.level is funspec.FitLevel.UNSUPPORTED:
            raise QuestionError(f"{signature.name} does not fit {adapter.name}: {fit.reason}")
    # The package may be installed from a source directory, which the sandbox
    # hides when it is inside the home directory.
    package = Path(funspec.__file__).parent
    print(os.pathsep.join(map(str, [package, *adapter.readable()])))


def print_path(args: argparse.Namespace) -> None:
    """
    Print the directories of the programs of the language, for the PATH.
    """
    # Never empty: an empty item of the PATH is the current directory, which
    # has the files of the student.
    programs = [*adapter_of(args.answer).executables(), Path(sys.executable)]
    print(os.pathsep.join(dict.fromkeys(str(p.parent) for p in programs)))


def print_digest(args: argparse.Namespace) -> None:
    """
    Print a hash of the files of the question.
    """
    digest = hashlib.sha256()
    for path in find_files(args.tests):
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    print(digest.hexdigest())


def export_job(args: argparse.Namespace) -> None:
    """
    Write the signatures and the inputs of the question.
    """
    args.job.write_text(json.dumps(funspec.job_to_json(*load_question(args.tests))))


#
# Inside the sandbox
#


def build(args: argparse.Namespace) -> None:
    """
    Compile the answer and the driver in a new directory.
    """
    calls = read_job(args.job)
    box = args.box.absolute()
    box.mkdir()
    submission = args.answer.read_text(encoding="utf-8", errors="replace")
    command = adapter_of(args.answer).build(submission, calls, box, funspec.Sandbox())
    (box / COMMAND).write_text(json.dumps(command))


def run(args: argparse.Namespace) -> None:
    """
    Run the compiled answer and write the report.
    """
    calls = read_job(args.job)
    box = args.box.absolute()
    command = json.loads((box / COMMAND).read_text())
    limits = funspec.Limits(call=args.timeout)
    report: dict[str, object] = {"load_error": None, "answers": []}
    try:
        answers = funspec.run_driver(command, calls, box, limits=limits)
        report["answers"] = funspec.answers_to_json(answers)
    except funspec.BuildError as e:
        report["load_error"] = str(e)
    args.report.write_text(json.dumps(report))


def read_job(path: Path) -> list[funspec.Call]:
    return funspec.job_from_json(json.loads(path.read_text()))


def adapter_of(answer: Path) -> funspec.Adapter:
    adapters = funspec.default_adapters()
    if (adapter := adapters.get(answer.suffix[1:])) is None:
        known = ", ".join(f".{extension}" for extension in adapters)
        raise QuestionError(f"unknown language of {answer.name}: the answer file ends in {known}")
    return adapter


if __name__ == "__main__":
    sys.exit(main())
