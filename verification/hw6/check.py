from math import gcd
from pathlib import Path

from funny.frontend.parser import parse
from funny.frontend.semantic import analyze
from funny.ir.core import lower
from funny.ir.eval import execute
from funny.ir.optimize import optimize
from funny.lexer.lexer import build_lexer


def check_examples() -> None:
    source = Path(__file__).with_name("fragments.funny").read_text(encoding="utf-8")
    lexer, _, _ = build_lexer(verbose=False)
    module = parse(lexer.tokenize(source))
    diagnostics = analyze(module)
    if diagnostics:
        raise SystemExit("\n".join(map(str, diagnostics)))
    before = lower(module)
    after = optimize(before)
    examples = {
        "absValue": (
            [(-2147483647,), (-7,), (0,), (7,), (2147483647,)],
            lambda x: x >= -2147483647,
            abs,
        ),
        "clamp": (
            [(-1, 0, 10), (0, 0, 10), (5, 0, 10), (10, 0, 10), (11, 0, 10),
             (0, 3, 3), (0, -2147483648, 2147483647)],
            lambda x, lo, hi: lo <= hi,
            lambda x, lo, hi: min(max(x, lo), hi),
        ),
        "sumTo": (
            [(0,), (1,), (10,), (65534,), (65535,)],
            lambda n: 0 <= n <= 65535,
            lambda n: n * (n + 1) // 2,
        ),
        "gcd": (
            [(0, 17), (17, 0), (54, 24), (35, 64), (12, 12),
             (2147483647, 2147483646), (0, 2147483647)],
            lambda x, y: x >= 0 and y >= 0 and (x > 0 or y > 0),
            gcd,
        ),
    }

    for name, (inputs, precondition, reference) in examples.items():
        for args in inputs:
            if not precondition(*args):
                raise AssertionError(f"{name}{args} does not meet the precondition")
            expected = (reference(*args),)
            for stage, ir in (("before", before), ("after", after)):
                actual = execute(ir, name, *args, max_blocks=150_000)
                if actual != expected:
                    raise AssertionError(f"{name}{args} ({stage}): {actual} != {expected}")
        print(f"{name}: {len(inputs)} cases passed before and after optimization")


if __name__ == "__main__":
    check_examples()
