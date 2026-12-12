"""Reference execution of HW4 IR for before/after comparisons."""

from funny.ir.core import ARITHMETIC, COMPARISONS, Constant, ModuleIR, evaluate_scalar, int32


ANNOTATIONS = {"assert", "assume", "invariant"}


def _checked_index(array: tuple[int, ...], index: int) -> int:
    if not 0 <= index < len(array):
        raise IndexError(f"Array index {index} out of bounds for length {len(array)}")
    return index


def _set_element(array: tuple[int, ...], index: int, value: int) -> tuple[int, ...]:
    if index < 0:
        raise IndexError(f"Array index {index} out of bounds for length {len(array)}")
    if index >= len(array):
        gap = index - len(array)
        return array + (0,) * gap + (value,)
    return array[:index] + (value,) + array[index + 1:]


def execute(module: ModuleIR, name: str, *args, max_blocks: int = 100_000) -> tuple:
    """Execute a function and return its results in declaration order."""
    functions = {function.name: function for function in module.functions}
    blocks = {
        function.name: {block.label: block for block in function.blocks}
        for function in module.functions
    }
    remaining = max_blocks

    def call(function_name, arguments):
        nonlocal remaining
        function = functions[function_name]
        frame = dict(zip(function.params, arguments, strict=True))
        frame.update(
            (slot, ()) for slot in (*function.results, *function.locals)
            if slot.type == "int[]"
        )

        def read(operand):
            if isinstance(operand, Constant):
                return operand.value
            if operand not in frame:
                raise RuntimeError(f"Read of uninitialized {operand} in {function_name}")
            return frame[operand]

        label = function.entry
        while True:
            if remaining <= 0:
                raise RuntimeError("IR execution exceeded the block limit")
            remaining -= 1
            block = blocks[function_name][label]
            for instruction in block.instructions:
                op = instruction.op
                if op in ANNOTATIONS:
                    continue
                values = tuple(map(read, instruction.args))
                if op == "call":
                    outputs = call(instruction.callee, values)
                elif op == "mov":
                    outputs = values
                    
                elif op == "length":
                    outputs = (len(values[0]),)
                elif op == "get":
                    array, index = values
                    outputs = (array[_checked_index(array, index)],)
                elif op == "set":
                    outputs = (_set_element(*values),)
                elif op in ARITHMETIC or op in COMPARISONS:
                    outputs = (evaluate_scalar(op, values),)
                else:
                    raise ValueError(f"Unknown IR instruction {op}")
                frame.update(zip(instruction.defs, outputs, strict=True))

            terminator = block.terminator
            if terminator.op == "return":
                return tuple(map(read, terminator.args))
            if terminator.op == "jump":
                label, = terminator.targets
            elif terminator.op == "branch":
                yes, no = terminator.targets
                label = yes if read(terminator.args[0]) else no
            else:
                raise ValueError(f"Unknown IR terminator {terminator.op}")

    params = functions[name].params
    arguments = tuple(
        tuple(map(int32, arg)) if param.type == "int[]" else int32(arg)
        for param, arg in zip(params, args, strict=True)
    )
    return call(name, arguments)
