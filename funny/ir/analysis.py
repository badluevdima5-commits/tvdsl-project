from dataclasses import dataclass
from itertools import combinations

from funny.ir.core import FunctionIR, Location, Operand


def successors(function: FunctionIR) -> dict[str, tuple[str, ...]]:
    return {block.label: block.terminator.targets for block in function.blocks}


def locations(operands: tuple[Operand, ...]) -> set[Location]:
    return {operand for operand in operands if isinstance(operand, Location)}


@dataclass
class Liveness:
    live_in: dict[str, set[Location]]
    live_out: dict[str, set[Location]]


def liveness(function: FunctionIR) -> Liveness:
    edges = successors(function)
    uses = {}
    defs = {}
    for block in function.blocks:
        used = locations(block.terminator.args)
        defined = set()
        for instruction in reversed(block.instructions):
            used.difference_update(instruction.defs)
            used.update(locations(instruction.args))
            defined.update(instruction.defs)
        uses[block.label] = used
        defs[block.label] = defined

    live_in = {label: set() for label in edges}
    live_out = {label: set() for label in edges}
    changed = True
    while changed:
        changed = False
        for block in reversed(function.blocks):
            label = block.label
            outgoing = set().union(*(live_in[target] for target in edges[label]))
            incoming = uses[label] | (outgoing - defs[label])
            changed |= incoming != live_in[label]
            live_out[label] = outgoing
            live_in[label] = incoming
    return Liveness(live_in, live_out)


def interference(function: FunctionIR) -> dict[Location, set[Location]]:
    """Connect simultaneous temporaries, including writes that would clobber live values."""
    live_out = liveness(function).live_out
    graph: dict[Location, set[Location]] = {}

    def add_conflicts(values: set[Location]) -> None:
        temps = [value for value in values if value.temporary]
        for temp in temps:
            graph.setdefault(temp, set())
        for left, right in combinations(temps, 2):
            graph[left].add(right)
            graph[right].add(left)

    for block in function.blocks:
        live = live_out[block.label] | locations(block.terminator.args)
        add_conflicts(live)
        for instruction in reversed(block.instructions):
            live.difference_update(instruction.defs)
            add_conflicts(live | set(instruction.defs))
            live.update(locations(instruction.args))
            add_conflicts(live)
    return graph


def greedy_color(graph: dict[Location, set[Location]]) -> dict[Location, int]:
    colors = {}
    for value in sorted(graph, key=lambda item: (-len(graph[item]), item.name)):
        used = {colors[neighbor] for neighbor in graph[value] if neighbor in colors}
        color = 0
        while color in used:
            color += 1
        colors[value] = color
    return colors
