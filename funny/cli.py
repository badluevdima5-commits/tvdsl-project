import argparse
from pathlib import Path
import sys

from funny.frontend.ast_printer import ast_to_json, print_ast
from funny.ir.core import lower
from funny.ir.optimize import OptimizationOptions, optimize
from funny.ir.report import render
from funny.lexer.lexer import build_lexer
from funny.frontend.parser import ParseError, parse
from funny.frontend.semantic import analyze


def main() -> int:
    cli = argparse.ArgumentParser(description="Funny lexer, parser, semantic analyzer and IR generator")
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("input_file", nargs="?", type=Path, help="Funny source file")
    source.add_argument("--stdin", action="store_true", help="read Funny source from stdin")
    stage = cli.add_mutually_exclusive_group()
    stage.add_argument("--parse-only", action="store_true", help="output the AST before semantic analysis")
    stage.add_argument("--ir", action="store_true", help="output IR, CFG, conflicts, and metrics before and after optimization")
    cli.add_argument("--json", action="store_true", help="output JSON")
    cli.add_argument("--no-opt", action="store_true", help="disable all IR optimizations")
    cli.add_argument("--no-const-prop", action="store_true", help="disable local constant propagation and folding")
    cli.add_argument("--no-simplify", action="store_true", help="disable algebraic simplification")
    cli.add_argument("--no-dce", action="store_true", help="disable dead-code elimination")
    args = cli.parse_args()
    if not args.ir and (args.no_opt or args.no_const_prop or args.no_simplify or args.no_dce):
        cli.error("IR optimization flags require --ir")

    try:
        source_text = sys.stdin.read() if args.stdin else args.input_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"Error reading source: {error}", file=sys.stderr)
        return 1

    lexer, dfa_size, minimized_size = build_lexer(verbose=False)
    print(f"DFA: {dfa_size} states → {minimized_size} states after minimization", file=sys.stderr)
    try:
        tokens = lexer.tokenize(source_text)
    except ValueError as error:
        print(f"Lexical error: {error}", file=sys.stderr)
        return 1
    try:
        module = parse(tokens)
    except ParseError as error:
        for diagnostic in error.errors:
            print(f"Parse error: {diagnostic}", file=sys.stderr)
        return 1

    diagnostics = [] if args.parse_only else analyze(module)
    for diagnostic in diagnostics:
        print(f"Semantic error: {diagnostic}", file=sys.stderr)
    if args.ir:
        if diagnostics:
            return 1
        options = OptimizationOptions(
            constant_propagation=not (args.no_opt or args.no_const_prop),
            simplify=not (args.no_opt or args.no_simplify),
            dce=not (args.no_opt or args.no_dce),
        )
        before = lower(module)
        print(render(before, optimize(before, options), as_json=args.json))
    else:
        print(ast_to_json(module) if args.json else print_ast(module))
    return int(bool(diagnostics))
