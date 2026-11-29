"""Block-local constant propagation, simplification and dead-code elimination."""

from dataclasses import dataclass, replace

from funny.ir.core import (
    ARITHMETIC, COMPARISONS, Constant, FunctionIR, Instruction, Location,
    ModuleIR, Operand, evaluate_scalar,
)
from funny.ir.analysis import liveness, locations


@dataclass(frozen=True)
class OptimizationOptions:
    constant_propagation: bool = True
    simplify: bool = True
    dce: bool = True


def optimize(module: ModuleIR, options: OptimizationOptions = OptimizationOptions()) -> ModuleIR:
    return replace(module, functions=tuple(_optimize_function(fn, options) for fn in module.functions))


def _substitute(args: tuple[Operand, ...], constants: dict[Location, Constant]) -> tuple[Operand, ...]:
    return tuple(constants.get(arg, arg) if isinstance(arg, Location) else arg for arg in args)


def _move(instruction: Instruction, value: Operand) -> Instruction:
    return replace(instruction, op="mov", args=(value,))


def _fold(instruction: Instruction) -> Instruction:
    if instruction.op not in ARITHMETIC and instruction.op not in COMPARISONS:
        return instruction
    if not all(isinstance(arg, Constant) for arg in instruction.args):
        return instruction
    values = tuple(arg.value for arg in instruction.args)
    if instruction.op == "/" and values[1] == 0:
        return instruction
    return _move(instruction, Constant(evaluate_scalar(instruction.op, values)))


def _simplify(instruction: Instruction) -> Instruction:
    op = instruction.op
    if op not in ("+", "-", "*", "/"):
        return instruction
    left, right = instruction.args
    zero, one = Constant(0), Constant(1)
    if (op in ("+", "-") and right == zero) or (op in ("*", "/") and right == one):
        return _move(instruction, left)
    if (op == "+" and left == zero) or (op == "*" and left == one):
        return _move(instruction, right)
    if (op == "*" and zero in (left, right)) or (op == "-" and left == right):
        return _move(instruction, zero)
    return instruction


def _optimize_function(function: FunctionIR, options: OptimizationOptions) -> FunctionIR:
    blocks = []
    for block in function.blocks:
        constants = {}
        instructions = []
        for instruction in block.instructions:
            if options.constant_propagation and instruction.predicate is None:
                instruction = replace(instruction, args=_substitute(instruction.args, constants))
                instruction = _fold(instruction)
            if options.simplify:
                instruction = _simplify(instruction)
            if options.constant_propagation:
                for target in instruction.defs:
                    constants.pop(target, None)
                if instruction.op == "mov" and isinstance(instruction.args[0], Constant):
                    constants[instruction.defs[0]] = instruction.args[0]
            instructions.append(instruction)
        terminator = replace(block.terminator, args=_substitute(block.terminator.args, constants))
        blocks.append(replace(block, instructions=tuple(instructions), terminator=terminator))
    function = replace(function, blocks=tuple(blocks))
    return _eliminate_dead_code(function) if options.dce else function


def _is_removable(instruction: Instruction) -> bool:
    if instruction.op == "/":
        divisor = instruction.args[1]
        return isinstance(divisor, Constant) and divisor.value != 0
    return instruction.op in ARITHMETIC or instruction.op in COMPARISONS or instruction.op in ("mov", "length")


def _eliminate_dead_code(function: FunctionIR) -> FunctionIR:
    live_out = liveness(function).live_out
    blocks = []
    for block in function.blocks:
        live = live_out[block.label] | locations(block.terminator.args)
        kept = []
        for instruction in reversed(block.instructions):
            if _is_removable(instruction) and live.isdisjoint(instruction.defs):
                continue
            kept.append(instruction)
            live.difference_update(instruction.defs)
            live.update(locations(instruction.args))
        blocks.append(replace(block, instructions=tuple(reversed(kept))))
    return replace(function, blocks=tuple(blocks))
