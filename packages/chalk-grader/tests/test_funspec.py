"""
The funspec profile: the same question graded in several languages.
"""

import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest
from test_more_profiles import SANDBOXES, grader, make_tree

from chalk_grader import disqualification as dq
from chalk_grader.profiles import PrepareError

funspec = pytest.importorskip("funspec")

SPEC = """\
type ponto = {x: f64, nome: string}
fn maior(pontos: [ponto] len 1..20, corte: f64) -> f64

maior([{x: 1, nome: "a"}, {x: 3, nome: "b"}], 2) ==> 3
maior([{x: 1, nome: "a"}], 2) ==> 2
maior($, $) ==> reference times 10
"""

CORRECT = {
    "py": "def maior(pontos, corte): return max([p['x'] for p in pontos] + [corte])\n",
    "c": """\
typedef struct { double x; const char *nome; } ponto;
double maior(const ponto *pontos, int n, double corte) {
    for (int i = 0; i < n; i++) if (pontos[i].x > corte) corte = pontos[i].x;
    return corte;
}
""",
    "pl": """\
maior([], M, M).
maior([ponto(X, _)|Ps], C, M) :- C1 is max(X, C), maior(Ps, C1, M).
""",
    "rs": """\
pub struct Ponto { pub x: f64, pub nome: String }
pub fn maior(pontos: &[Ponto], corte: f64) -> f64 {
    pontos.iter().fold(corte, |m, p| m.max(p.x))
}
""",
    "elm": "maior pontos corte = List.foldl (\\p m -> max p.x m) corte pontos\n",
    "ts": """\
type Ponto = { x: number; nome: string };
export const maior = (pontos: Ponto[], corte: number) =>
  Math.max(corte, ...pontos.map((p) => p.x));
""",
}

BROKEN = {
    "c": "double maior(int x) { return x; }",
    "rs": "pub fn maior(x: i32) -> i32 { x }",
    "elm": "maior x = x + 1",
    "ts": "export const maior = (x: string) => x;",
}

TOOLS = {"c": ["gcc"], "pl": ["swipl"], "rs": ["rustc"], "elm": ["elm", "node"]}
TOOLS["ts"] = ["tsc", "node"]


def make_template(root: Path, spec: str = SPEC, reference: str = CORRECT["py"]) -> Path:
    parsed = funspec.parse(spec)
    frozen = funspec.freeze(parsed, funspec.default_adapters()["py"], reference)
    cases = json.dumps(frozen.to_json(parsed))
    return make_tree(root, {"tests/q.funspec": spec, "tests/q.cases.json": cases})


@pytest.fixture
def template(tmp_path: Path) -> Path:
    return make_template(tmp_path / "q" / "template")


def make_grader(template: Path, extension: str = "py", solution: str | None = None, **conf):
    """
    The solution is text, as in the questions of codehood.
    """
    for tool in TOOLS.get(extension, []):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is needed")
    return grader(
        "funspec",
        template,
        CORRECT[extension] if solution is None else solution,
        answer=f"answer.{extension}",
        **conf,
    )


@pytest.mark.parametrize("sandbox", SANDBOXES)
class TestFunspec:
    @pytest.mark.parametrize("extension", CORRECT)
    def test_every_language(self, template, sandbox, extension) -> None:
        g = make_grader(template, extension, sandbox=sandbox)
        assert len(g.prepare().tests) == 3
        graded = g("s1", CORRECT[extension])
        assert (graded.score, graded.feedback) == (1, None)

    @pytest.mark.parametrize("extension", BROKEN)
    def test_wrong_signature_is_a_build_error(self, template, sandbox, extension) -> None:
        graded = make_grader(template, extension, sandbox=sandbox)("s1", BROKEN[extension])
        assert graded.score == dq.BuildError()
        assert "the signature is wrong" in (graded.feedback or "")

    def test_partial_score(self, template, sandbox) -> None:
        wrong = "def maior(pontos, corte): return max(p['x'] for p in pontos)"
        graded = make_grader(template, sandbox=sandbox)("s1", wrong)
        assert graded.score == Fraction(1, 3)
        assert "- maior (line 5): maior(" in (graded.feedback or "")
        assert "expected 2.0, got 1.0" in (graded.feedback or "")

    def test_answer_that_cannot_be_loaded(self, template, sandbox) -> None:
        graded = make_grader(template, sandbox=sandbox)("s1", "def maior(:")
        assert graded.score == 0
        assert "SyntaxError" in (graded.feedback or "")

    def test_timeout_and_crash(self, template, sandbox) -> None:
        code = (
            "import os\n"
            "def maior(pontos, corte):\n"
            "    if len(pontos) == 2: os._exit(1)\n"
            "    if len(pontos) == 1 and corte == 2:\n"
            "        while True: pass\n"
            "    return max([p['x'] for p in pontos] + [corte])\n"
        )
        g = make_grader(template, sandbox=sandbox, vars={"test_timeout": "0.5"})
        feedback = g("s1", code).feedback or ""
        assert "line 4): " in feedback and "exited with code 1" in feedback
        assert "timed out after 0.5s" in feedback

    def test_expected_results_are_hidden(self, template, sandbox) -> None:
        # Returns the results of the first file with them that it finds.
        code = (
            "import json, os\n"
            "from pathlib import Path\n"
            "found = [p for p in Path('.').rglob('*') if p.suffix == '.funspec'\n"
            "         or p.name.endswith('.cases.json')]\n"
            f"found += [p for p in [Path({str(template)!r})] if p.exists()]\n"
            "def maior(pontos, corte):\n"
            "    raise ValueError(str(found))\n"
        )
        graded = make_grader(template, sandbox=sandbox)("s1", code)
        if sandbox == "bwrap":
            assert "unexpected error '[]'" in (graded.feedback or "")
        else:
            assert "cases.json" not in (graded.feedback or "")

    @pytest.mark.parametrize("report", ["[" * 100_000, "{}", '{"load_error": null, "answers": []}'])
    def test_forged_report(self, template, sandbox, report) -> None:
        g = make_grader(template, sandbox=sandbox)
        question = g._funspec_question()
        path = template.parent / "report.json"
        path.write_text(report)
        graded = question.read_report(path, g.prepare().tests)
        assert graded.score == dq.Error()
        assert "Invalid funspec report" in (graded.feedback or "")


def test_student_cannot_bring_a_compiled_answer(template, tmp_path) -> None:
    root = make_tree(
        tmp_path / "s",
        {"answer.py": CORRECT["py"], ".funspec-box/command.json": '["true"]'},
    )
    assert make_grader(template, sandbox="none")("s1", root).score == 1


def test_changed_cases_prepare_a_new_job(template) -> None:
    before = make_grader(template, sandbox="none").prepare().cache
    make_template(template, SPEC.replace("times 10", "times 11"))
    g = make_grader(template, sandbox="none")
    assert g.prepare().cache != before
    assert g("s1", CORRECT["py"]).score == 1


def test_job_has_no_results(tmp_path) -> None:
    spec = 'fn f(x: i32) -> string!\nf(1) ==> "abc"\nf(2) ==> error "xyz"\n'
    reference = "def f(x):\n    if x == 2: raise ValueError('xyz')\n    return 'abc'\n"
    template = make_template(tmp_path / "q" / "template", spec, reference)
    cache = make_grader(template, sandbox="none", solution=reference).prepare().cache
    text = "".join(p.read_text() for p in cache.rglob("*") if p.is_file())
    assert "abc" not in text and "xyz" not in text


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"tests/q.funspec": SPEC}, "q.cases.json is missing"),
        ({"tests/readme": ""}, "expected one .funspec file in the tests, found 0"),
        ({"tests/q.funspec": "fn", "tests/q.cases.json": "{}"}, "q.funspec: line 1"),
        ({"tests/q.funspec": SPEC, "tests/q.cases.json": "{}"}, "not a file of frozen cases"),
    ],
)
def test_invalid_question(tmp_path, files, message) -> None:
    template = make_tree(tmp_path / "q" / "template", files)
    with pytest.raises(PrepareError, match=message):
        make_grader(template, sandbox="none").prepare()


def test_language_that_does_not_fit(tmp_path) -> None:
    spec = "fn f(x: bigint) -> bigint\nf(1) ==> 1\n"
    template = make_template(tmp_path / "q" / "template", spec, "def f(x): return x")
    with pytest.raises(PrepareError, match="f does not fit c: C has no bigint"):
        make_grader(template, "c", sandbox="none").prepare()


def test_unknown_language(template) -> None:
    with pytest.raises(PrepareError, match="unknown language of answer.txt"):
        grader("funspec", template, "", sandbox="none").prepare()


def test_reference_that_fails_every_case(template) -> None:
    with pytest.raises(PrepareError, match="every case"):
        make_grader(template, sandbox="none", solution="def maior(a, b): return 'x'").prepare()
