from dataclasses import dataclass, fields, is_dataclass
import json

from funny.frontend.ast_printer import ASTPrinter
from funny.ir.core import FunctionIR, ModuleIR, Operand
from funny.ir.analysis import greedy_color, interference, liveness, successors


@dataclass
class FunctionReport:
    ir: FunctionIR
    cfg: dict[str, tuple[str, ...]]
    live_in: dict[str, list[str]]
    live_out: dict[str, list[str]]
    conflicts: dict[str, list[str]]
    coloring: dict[str, int]
    metrics: dict[str, int]


def _report(function: FunctionIR) -> FunctionReport:
    live = liveness(function)
    graph = interference(function)
    colors = greedy_color(graph)
    return FunctionReport(
        ir=function,
        cfg=successors(function),
        live_in={label: sorted(map(str, values)) for label, values in live.live_in.items()},
        live_out={label: sorted(map(str, values)) for label, values in live.live_out.items()},
        conflicts={str(temp): sorted(map(str, graph[temp])) for temp in sorted(graph, key=str)},
        coloring={str(temp): colors[temp] for temp in sorted(colors, key=str)},
        metrics={
            "instructions": sum(len(block.instructions) + 1 for block in function.blocks),
            "temporaries": len(graph),
            "colors": len(set(colors.values())),
        },
    )


def _operands(args: tuple[Operand, ...]) -> str:
    return ", ".join(map(str, args))


def _text(report: FunctionReport) -> str:
    function = report.ir
    printer = ASTPrinter()

    def declarations(slots):
        return ", ".join(f"{slot}: {slot.type}" for slot in slots)

    lines = [f"function {function.name}({declarations(function.params)})"
             f" returns ({declarations(function.results)})"]
    if function.locals:
        lines.append(f"  locals {declarations(function.locals)}")
    for name, predicate in (("requires", function.requires), ("ensures", function.ensures)):
        if predicate is not None:
            lines.append(f"  {name} {printer.print_predicate(predicate)}")
    for block in function.blocks:
        lines.append(f"{block.label}:")
        for instruction in block.instructions:
            if instruction.predicate is not None:
                lines.append(f"  {instruction.op} {printer.print_predicate(instruction.predicate)}")
                continue
            lhs = declarations(instruction.defs)
            op = f"call {instruction.callee}" if instruction.op == "call" else instruction.op
            lines.append(f"  {lhs} = {op}({_operands(instruction.args)})")
        term = block.terminator
        args = ", ".join([*map(str, term.args), *term.targets])
        lines.append(f"  {term.op} {args}")
    lines.append("CFG")
    for label, edges in report.cfg.items():
        incoming = ", ".join(report.live_in[label])
        outgoing = ", ".join(report.live_out[label])
        lines.append(f"  {label} -> {', '.join(edges) or '∅'} | IN {{{incoming}}} OUT {{{outgoing}}}")
    lines.append("Interference graph and colors")
    for temp, neighbors in report.conflicts.items():
        lines.append(f"  {temp} -> {', '.join(neighbors) or '∅'} | color {report.coloring[temp]}")
    metrics = ", ".join(f"{name}={count}" for name, count in report.metrics.items())
    lines.append(f"Metrics: {metrics}")
    return "\n".join(lines)


class _IRJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if is_dataclass(obj):
            return {"_type": type(obj).__name__, **{field.name: getattr(obj, field.name) for field in fields(obj)}}
        return super().default(obj)


def render(before: ModuleIR, after: ModuleIR, *, as_json: bool = False) -> str:
    reports = {
        "before": [_report(function) for function in before.functions],
        "after": [_report(function) for function in after.functions],
    }
    if as_json:
        return json.dumps({"formulas": before.formulas, **reports}, cls=_IRJSONEncoder, indent=2)
    sections = []
    if before.formulas:
        printer = ASTPrinter()
        sections.append("=== Formulas ===\n" + "\n".join(map(printer.print_formula, before.formulas)))
    for stage, functions in reports.items():
        sections.append(f"=== IR {stage} optimization ===")
        sections.extend(_text(function) for function in functions)
    return "\n\n".join(sections)
