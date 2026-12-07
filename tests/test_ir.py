import json
from pathlib import Path
import subprocess
import sys

import pytest

from funny.ir.core import Constant, lower
from funny.ir.analysis import greedy_color, interference, liveness, successors
from funny.ir.eval import execute
from funny.ir.optimize import OptimizationOptions, optimize
from funny.lexer.lexer import build_lexer
from funny.frontend.parser import parse
from funny.frontend.semantic import analyze


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def lexer():
    return build_lexer()[0]


def compile_ir(lexer, source):
    module = parse(lexer.tokenize(source))
    assert analyze(module) == []
    return lower(module)


@pytest.mark.parametrize(
    "example,function,args,expected",
    [
        ("hw4_optimization", "compute", (-2,), (19,)),
        ("hw4_optimization", "compute", (0,), (19,)),
        ("hw4_optimization", "compute", (1,), (21,)),
        ("hw4_optimization", "compute", (4,), (36,)),
        ("array_max", "arrayMax", ((1, 5, 3), 3), (5,)),
        ("binary_search", "binarySearch", ((1, 3, 8, 13), 8, 4), (2,)),
        ("binary_search", "binarySearch", ((), 8, 0), (-1,)),
        ("divmod", "testDivmod", (-7, 2), (-3, -1)),
        ("factorial", "factorial", (0,), (1,)),
        ("factorial", "factorial", (5,), (120,)),
        ("gcd", "gcd", (54, 24), (6,)),
    ],
)
def test_execution_before_and_after(lexer, example, function, args, expected):
    before = compile_ir(lexer, (ROOT / "examples" / f"{example}.funny").read_text())
    assert execute(before, function, *args) == expected
    assert execute(optimize(before), function, *args) == expected


def test_calls_recursion_and_functional_array_updates(lexer):
    before = compile_ir(lexer, """
        update(a: int[], i: int) returns b: int[], original: int {
            b = a;
            b[i] = b[i] + 1;
            original = a[i];
        }
        fact(n: int) returns r: int {
            if (n < 2) r = 1; else r = n * fact(n - 1);
        }
        caller(a: int[], i: int) returns r: int uses copy, old {
            copy, old = update(a, i);
            r = copy[i] + old + length(a) + fact(5);
        }
    """)
    argument = [3, 5]
    for ir in (before, optimize(before)):
        assert execute(ir, "update", argument, 0) == ((4, 5), 3)
        assert execute(ir, "caller", argument, 0) == (129,)
        assert argument == [3, 5]


def test_array_results_and_locals_start_empty(lexer):
    before = compile_ir(lexer, """
        empty() returns r: int[] {}
        foo() returns r: int[] r[1] = 42;
        make() returns r: int[], initialLength: int uses local: int[], inferred {
            initialLength = length(local);
            inferred[0] = 7;
            r = inferred;
        }
    """)
    for ir in (before, optimize(before)):
        assert execute(ir, "empty") == ((),)
        assert execute(ir, "foo") == ((0, 42),)
        assert execute(ir, "make") == ((7,), 0)


def test_array_growth_preserves_original_and_length(lexer):
    before = compile_ir(lexer, """
        grow(a: int[]) returns original: int[], updated: int[], size: int {
            updated = a;
            original = updated;
            updated[length(updated)] = 6;
            updated[4] = 9;
            size = length(updated);
        }
    """)
    argument = [3, 5]
    for ir in (before, optimize(before)):
        assert execute(ir, "grow", argument) == ((3, 5), (3, 5, 6, 0, 9), 5)
        assert argument == [3, 5]


def test_runtime_integer_semantics(lexer):
    before = compile_ir(lexer, """
        calc() returns a: int, b: int, c: int {
            a = 2147483647 + 1;
            b = -7 / 3;
            c = -2147483648 / -1;
        }
    """)
    for ir in (before, optimize(before)):
        assert execute(ir, "calc") == (-2147483648, -2, -2147483648)


@pytest.mark.parametrize(
    "body,exception",
    [
        ("dead = 1 / n;", ZeroDivisionError),
        ("dead = 1 / 0;", ZeroDivisionError),
        ("dead = a[-1];", IndexError),
        ("dead = a[n];", IndexError),
        ("copy = a; copy[n - 1] = 99;", IndexError),
        ("dead = divide(n);", ZeroDivisionError),
    ],
)
def test_dce_preserves_unused_operations_that_can_trap(lexer, body, exception):
    before = compile_ir(lexer, f"""
        divide(n: int) returns r: int {{ r = 1 / n; }}
        example(a: int[], n: int) returns r: int uses dead: int, copy: int[] {{
            {body}
            r = 0;
        }}
    """)
    for ir in (before, optimize(before)):
        with pytest.raises(exception):
            execute(ir, "example", (), 0)


def test_short_circuit_avoids_trapping_rhs(lexer):
    before = compile_ir(lexer, """
        choose(n: int) returns r: int {
            if (n != 0 and 1/n == 0) r = 100; else r = 1;
            if (n == 0 or 1/n == 0) r = r + 2;
            if (n != 0 -> 1/n == 0) r = r + 4;
            if (not (n == 0)) r = r + 8;
        }
    """)
    for ir in (before, optimize(before)):
        assert execute(ir, "choose", 0) == (7,)
        assert execute(ir, "choose", 2) == (114,)
        assert execute(ir, "choose", 1) == (9,)


def test_loop_edges_and_liveness(lexer):
    before = compile_ir(lexer, """
        sum(n: int) returns r: int uses i {
            i = 0; r = 0;
            while (i < n) { r = r + i; i = i + 1; }
        }
    """)
    for module in (before, optimize(before)):
        function, = module.functions
        entry, header, body, exit_block = (block.label for block in function.blocks)
        assert successors(function) == {entry: (header,), header: (body, exit_block),
                                         body: (header,), exit_block: ()}
        live = liveness(function)
        assert {str(value) for value in live.live_out[body]} == {"@n", "@i", "@r"}
        assert {str(value) for value in live.live_in[exit_block]} == {"@r"}


def test_graph_and_greedy_coloring(lexer):
    before = compile_ir(lexer, """
        calc(x: int, y: int) returns r: int { r = (x + 1) * (y - 1); }
        pair(n: int) returns a: int, b: int { a = n; b = n; }
        call(n: int) returns r: int uses ignored {
            r, ignored = pair(n);
        }
    """)
    for module in (before, optimize(before)):
        arithmetic, _, caller = module.functions
        for function in (arithmetic, caller):
            graph = interference(function)
            instruction = function.blocks[0].instructions[0]
            if function is arithmetic:
                left, right = function.blocks[0].instructions[2].args
            else:
                left, right = instruction.defs
            assert right in graph[left] and left in graph[right]
            coloring = greedy_color(graph)
            assert len(set(coloring.values())) == 2
            assert all(coloring[node] != coloring[neighbor] for node in graph for neighbor in graph[node])


def test_optimization_options(lexer):
    before = compile_ir(lexer, """
        sample(n: int) returns r: int uses dead {
            dead = 2 + 3;
            r = n + 0;
        }
    """)
    assert optimize(before, OptimizationOptions(False, False, False)) == before
    only_constants = optimize(before, OptimizationOptions(True, False, False))
    only_algebra = optimize(before, OptimizationOptions(False, True, False))
    only_dce = optimize(before, OptimizationOptions(False, False, True))
    const_block = only_constants.functions[0].blocks[0]
    algebra_block = only_algebra.functions[0].blocks[0]
    dce_block = only_dce.functions[0].blocks[0]
    assert const_block.instructions[0].args == (Constant(5),)
    assert algebra_block.instructions[0].op == "+"
    assert algebra_block.instructions[2].op == "mov"
    assert [instruction.op for instruction in dce_block.instructions] == ["+", "mov"]


def test_cli_reports_cfg_conflicts_and_metrics():
    command = [
        sys.executable, str(ROOT / "main.py"), str(ROOT / "examples" / "hw4_optimization.funny"),
        "--ir", "--json",
    ]
    report = json.loads(subprocess.check_output(command, cwd=ROOT))
    before, = report["before"]
    after, = report["after"]
    assert before["cfg"] == after["cfg"]
    assert before["metrics"]["colors"] == after["metrics"]["colors"] == 2
    assert after["metrics"]["instructions"] < before["metrics"]["instructions"]
    assert after["metrics"]["temporaries"] < before["metrics"]["temporaries"]
    assert len(after["conflicts"]) == after["metrics"]["temporaries"]
    disabled = json.loads(subprocess.check_output([*command, "--no-opt"], cwd=ROOT))
    assert disabled["before"] == disabled["after"]


def test_cli_rejects_semantic_errors_before_lowering():
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--stdin", "--ir", "--json"],
        input="bad() returns r: int { r = unknown; }",
        text=True,
        capture_output=True,
        cwd=ROOT,
    )
    assert result.returncode == 1
    assert not result.stdout
    assert "Semantic error: 1:" in result.stderr
    assert "Unknown variable 'unknown'" in result.stderr
