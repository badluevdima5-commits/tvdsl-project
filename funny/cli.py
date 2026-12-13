import argparse
from pathlib import Path
from subprocess import CalledProcessError
import sys

from funny.frontend.ast_printer import ast_to_json, print_ast
from funny.ir.core import lower
from funny.ir.optimize import OptimizationOptions, optimize
from funny.ir.report import render
from funny.jvm.toolchain import compile_jvm, default_class_name, run_jvm
from funny.lexer.lexer import build_lexer
from funny.frontend.parser import ParseError, parse
from funny.frontend.semantic import analyze


def main() -> int:
    cli = argparse.ArgumentParser(description="Funny compiler and JVM launcher")
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("input_file", nargs="?", type=Path, help="Funny source file")
    source.add_argument("--stdin", action="store_true", help="read Funny source from stdin")
    stage = cli.add_mutually_exclusive_group()
    stage.add_argument("--parse-only", action="store_true", help="output the AST before semantic analysis")
    stage.add_argument("--ir", action="store_true", help="output IR, CFG, conflicts, and metrics before and after optimization")
    stage.add_argument("--jvm", action="store_true", help="compile a JVM class")
    cli.add_argument("--run", metavar="FUNCTION", help="compile and run an exported function on the JVM")
    cli.add_argument("--arg", action="append", default=[], metavar="VALUE",
                     help="argument for --run, repeat for each int or int[] argument")
    cli.add_argument("--class-name", help="name of the generated JVM class")
    cli.add_argument("--out-dir", type=Path, help="JVM output directory (default: build/jvm)")
    cli.add_argument("--runtime-jar", type=Path, help="course runtime JAR to use for ImmutableIntArray")
    cli.add_argument("--json", action="store_true", help="output JSON")
    cli.add_argument("--no-opt", action="store_true", help="disable all IR optimizations")
    cli.add_argument("--no-const-prop", action="store_true", help="disable local constant propagation and folding")
    cli.add_argument("--no-simplify", action="store_true", help="disable algebraic simplification")
    cli.add_argument("--no-dce", action="store_true", help="disable dead-code elimination")
    args = cli.parse_args()
    jvm = args.jvm or args.run is not None
    if args.run is not None and (args.ir or args.parse_only):
        cli.error("--run cannot be combined with --ir or --parse-only")
    if args.arg and args.run is None:
        cli.error("--arg requires --run")
    if not jvm and (args.class_name is not None or args.out_dir is not None or args.runtime_jar is not None):
        cli.error("JVM output options require --jvm or --run")
    if jvm and args.json:
        cli.error("--json is available for AST and IR output")
    if not (args.ir or jvm) and (args.no_opt or args.no_const_prop or args.no_simplify or args.no_dce):
        cli.error("Optimization flags require --ir, --jvm or --run")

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
    if args.ir or jvm:
        if diagnostics:
            return 1
        options = OptimizationOptions(
            constant_propagation=not (args.no_opt or args.no_const_prop),
            simplify=not (args.no_opt or args.no_simplify),
            dce=not (args.no_opt or args.no_dce),
        )
        before = lower(module)
        after = optimize(before, options)
        if args.ir:
            print(render(before, after, as_json=args.json))
        else:
            if args.run is not None and all(function.name != args.run for function in module.functions):
                print(f"JVM error: Unknown Funny function '{args.run}'", file=sys.stderr)
                return 1
            name = args.class_name if args.class_name is not None else default_class_name(args.input_file)
            try:
                class_file = compile_jvm(after, name, args.out_dir or Path("build/jvm"), args.runtime_jar)
                if args.run is not None:
                    return run_jvm(class_file, args.run, args.arg, args.runtime_jar)
            except (OSError, ValueError, CalledProcessError) as error:
                print(f"JVM error: {error}", file=sys.stderr)
                return 1
            print(class_file)
    else:
        print(ast_to_json(module) if args.json else print_ast(module))
    return int(bool(diagnostics))
