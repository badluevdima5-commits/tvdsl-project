import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from funny.frontend.parser import parse
from funny.frontend.semantic import analyze
from funny.ir.core import lower
from funny.ir.eval import execute
from funny.ir.optimize import optimize
from funny.jvm.toolchain import compile_jvm
from funny.lexer.lexer import build_lexer


ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("java", "javac", "javap")),
    reason="JVM integration tests require a JDK",
)


@pytest.fixture(scope="module")
def lexer():
    return build_lexer(verbose=False)[0]


def ir_from(lexer, source):
    module = parse(lexer.tokenize(source))
    assert analyze(module) == []
    return lower(module)


def java(class_file, name, args=(), extra_classpath=()):
    classpath = [*map(str, extra_classpath), str(class_file.parent)]
    return subprocess.run(
        ["java", "-Xverify:all", "-cp", os.pathsep.join(classpath), "FunnyLauncher",
         class_file.stem, name, *map(json.dumps, args)],
        capture_output=True, text=True,
    )


def cli(*args, source=None):
    return subprocess.run(
        [sys.executable, str(ROOT / "main.py"), *map(str, args)],
        input=source, cwd=ROOT, capture_output=True, text=True,
    )


@pytest.mark.parametrize(
    "example,name,args,expected",
    [
        ("factorial", "factorial", (5,), 120),
        ("binary_search", "binarySearch", ([1, 3, 8, 13], 8, 4), 2),
        ("binary_search", "binarySearch", ([], 8, 0), -1),
        ("gcd", "gcd", (54, 24), 6),
        ("divmod", "testDivmod", (-7, 2), [-3, -1]),
        ("jvm_arrays", "growEmpty", (), [42, 0, 0, 17]),
        ("jvm_arrays", "grow", ([3, 5],), [[3, 5, 0, 0, 17], 2]),
        ("jvm_arrays", "summarize", ([3, 5],), [2, 5, 17]),
    ],
)
def test_examples_match_ir_and_expected(lexer, tmp_path, example, name, args, expected):
    source = (ROOT / "examples" / f"{example}.funny").read_text()
    original = ir_from(lexer, source)
    for index, variant in enumerate((original, optimize(original))):
        class_file = compile_jvm(variant, f"Module{index}", tmp_path)
        result = java(class_file, name, args)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == expected
        interpreted = execute(variant, name, *args)
        if len(interpreted) == 1:
            interpreted = interpreted[0]
        assert json.loads(json.dumps(interpreted)) == expected


def test_cli_build_run_and_verify_jvm_abi(tmp_path):
    source = """
        quotient(a:int, b:int) returns q:int, r:int { q = a/b; r = a-q*b; }
        oldArray(a:int[]) returns r:int[] { r = a; }
    """
    result = cli("--stdin", "--jvm", "--class-name", "Probe", "--out-dir", tmp_path, source=source)
    assert result.returncode == 0, result.stderr
    class_file = tmp_path / "Probe.class"
    assert class_file.read_bytes()[:4] == b"\xca\xfe\xba\xbe"
    assert result.stdout.strip() == str(class_file)

    display = subprocess.check_output(["javap", "-s", "-classpath", str(tmp_path), "Probe"], text=True)
    assert "public final class Probe" in display
    assert "public static int[] quotient(int, int);" in display
    assert "(II)[I" in display
    assert "(LImmutableIntArray;)LImmutableIntArray;" in display

    result = cli("--stdin", "--run", "quotient", "--arg=-17", "--arg=5", "--no-opt",
                 "--class-name", "Probe", "--out-dir", tmp_path, source=source)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [-3, -2]


def test_arrays_keep_value_semantics_and_frame_defaults(lexer, tmp_path):
    ir = ir_from(lexer, """
        use(a: int[]) returns original: int[], updated: int[], size: int uses buf {
            original = a;
            buf = original;
            buf[1] = 4;
            buf[4] = 8;
            updated = buf;
            size = length(updated);
        }
        zero() returns r: int[] {}
        arg() returns r: int[] uses a { a[2] = 6; r = a; }
        checkCall() returns r: int uses a: int[] {
            a[0] = 42;
            a = zero();
            r = length(a);
        }
    """)
    class_file = compile_jvm(optimize(ir), "ArraysCase", tmp_path)
    for name, args, expected in [
        ("use", ([7, 9],), [[7, 9], [7, 4, 0, 0, 8], 5]),
        ("zero", (), []), ("arg", (), [0, 0, 6]), ("checkCall", (), 0),
    ]:
        result = java(class_file, name, args)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == expected


def test_recursion_short_circuit_annotations_and_jvm_ints(lexer, tmp_path):
    ir = ir_from(lexer, """
        fact(n: int) requires n >= 0 returns r: int ensures r > 0 {
            if (n <= 1) r = 1;
            else r = n * fact(n - 1);
        }
        calc(n: int) returns a: int, b: int, c: int, flag: int uses ok {
            assert n == 0;
            assume true;
            ok = true;
            if (ok == false or n != 0 and 1/n == 0) flag = 1; else flag = 0;
            a = 2147483647 + 1;
            b = -2147483648 / -1;
            c = fact(5);
        }
    """)
    for mode, variant in enumerate((ir, optimize(ir))):
        file = compile_jvm(variant, f"Recursive{mode}", tmp_path)
        result = java(file, "calc", (0,))
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == [-2147483648, -2147483648, 120, 0]


@pytest.mark.parametrize(
    "source,message",
    [
        ("broken() returns r: int { r = 2 }", "Parse error"),
        ("broken() returns r: int { r = absent; }", "Unknown variable"),
        ("broken(a:int[]) returns r:int { r = a + 1; }", "must have type int"),
        ("broken(n:int) returns r:int { n = 0; r = n; }", "read-only parameter"),
        ("broken(a:int[]) returns r:int { a[0] = 1; r = 0; }", "read-only parameter"),
        ("f(x:int) returns r:int { r = x; } broken() returns r:int { r = f(); }", "expects 1 argument"),
        ("f() returns r:int { r = 0; } broken() returns x:int,y:int { x,y = f(); }", "tuple assignment"),
    ],
)
def test_invalid_sources_emit_no_class(tmp_path, source, message):
    result = cli("--stdin", "--jvm", "--out-dir", tmp_path, source=source)
    assert result.returncode == 1
    assert message in result.stderr
    assert not list(tmp_path.iterdir())


def test_jvm_exceptions_survive_optimization(lexer, tmp_path):
    ir = ir_from(lexer, """
        divide(n: int) returns r: int uses unused { unused = 10 / n; r = 0; }
        read(a: int[], i: int) returns r: int uses unused { unused = a[i]; r = 0; }
        write(i: int) returns r: int uses unused { unused[i] = 42; r = 0; }
    """)
    for mode, variant in enumerate((ir, optimize(ir))):
        file = compile_jvm(variant, f"Traps{mode}", tmp_path)
        for name, args, exception in [
            ("divide", (0,), "ArithmeticException"),
            ("read", ([5], 1), "ArrayIndexOutOfBoundsException"),
            ("read", ([5], -1), "ArrayIndexOutOfBoundsException"),
            ("write", (-1,), "ArrayIndexOutOfBoundsException"),
        ]:
            result = java(file, name, args)
            assert result.returncode != 0
            assert exception in result.stderr


def test_wide_jvm_locals(lexer, tmp_path):
    locals_list = ", ".join(f"local{i}: int" for i in range(260))
    ir = ir_from(lexer, f"wide(n: int) returns r: int uses {locals_list} {{ local259 = n; r = local259; }}")
    result = java(compile_jvm(ir, "Wide", tmp_path), "wide", (42,))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "42"


def test_external_runtime_jar(lexer, tmp_path):
    ir = ir_from(lexer, "grow() returns r: int[] r[1] = 42;")
    default = tmp_path / "default"
    compile_jvm(ir, "Default", default)
    runtime_jar = tmp_path / "funny-runtime.jar"
    with ZipFile(runtime_jar, "w") as archive:
        archive.write(default / "ImmutableIntArray.class", "ImmutableIntArray.class")

    output = tmp_path / "external"
    result = cli("--stdin", "--run", "grow", "--out-dir", output, "--runtime-jar", runtime_jar,
                 source="grow() returns r: int[] r[1] = 42;")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [0, 42]
    assert not (output / "ImmutableIntArray.class").exists()
