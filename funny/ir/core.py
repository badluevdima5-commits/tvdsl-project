"""Typed three-address code and lowering from the checked Funny AST."""

from dataclasses import dataclass
from operator import add, eq, ge, gt, le, lt, mul, ne, neg, sub

from funny.frontend import ast_nodes as ast


@dataclass(frozen=True)
class Location:
    name: str
    type: str
    temporary: bool = False

    def __str__(self) -> str:
        return f"%{self.name}" if self.temporary else f"@{self.name}"


@dataclass(frozen=True)
class Constant:
    value: int | bool

    def __str__(self) -> str:
        return str(self.value).lower()


Operand = Location | Constant


@dataclass(frozen=True)
class Instruction:
    op: str
    defs: tuple[Location, ...] = ()
    args: tuple[Operand, ...] = ()
    callee: str | None = None
    predicate: ast.Predicate | None = None


@dataclass(frozen=True)
class Terminator:
    op: str
    args: tuple[Operand, ...] = ()
    targets: tuple[str, ...] = ()


@dataclass(frozen=True)
class BasicBlock:
    label: str
    instructions: tuple[Instruction, ...]
    terminator: Terminator


@dataclass(frozen=True)
class FunctionIR:
    name: str
    params: tuple[Location, ...]
    results: tuple[Location, ...]
    locals: tuple[Location, ...]
    blocks: tuple[BasicBlock, ...]
    requires: ast.Predicate | None
    ensures: ast.Predicate | None

    @property
    def entry(self) -> str:
        return self.blocks[0].label


@dataclass(frozen=True)
class ModuleIR:
    functions: tuple[FunctionIR, ...]
    formulas: tuple[ast.FormulaDef, ...]


def int32(value: int) -> int:
    return (value + 2**31) % 2**32 - 2**31


def trunc_div(left: int, right: int) -> int:
    quotient = abs(left) // abs(right)
    return -quotient if (left < 0) != (right < 0) else quotient


ARITHMETIC = {'+': add, '-': sub, '*': mul, '/': trunc_div, 'neg': neg}
COMPARISONS = {'==': eq, '!=': ne, '<': lt, '>': gt, '<=': le, '>=': ge}


def evaluate_scalar(op: str, args: tuple[int | bool, ...]) -> int | bool:
    if op in COMPARISONS:
        return COMPARISONS[op](*args)
    return int32(ARITHMETIC[op](*args))


def lower(module: ast.Module) -> ModuleIR:
    """Lower an AST after successful semantic analysis."""
    return ModuleIR(
        tuple(_Lowerer(function).lower() for function in module.functions),
        tuple(module.formulas),
    )


def _type_name(type_node: ast.Type | None) -> str:
    if type_node is None:
        raise ValueError("IR lowering requires an annotated AST")
    return str(type_node)


class _Lowerer:
    def __init__(self, function: ast.FunctionDef):
        self.function = function
        self.slots = {
            variable.name: Location(variable.name, _type_name(variable.var_type))
            for variable in (*function.params, *function.returns, *function.uses)
        }
        self.blocks: list[BasicBlock] = []
        self.instructions: list[Instruction] = []
        self.next_label = 0
        self.next_temp = 0
        self.label = self.new_label()

    def new_label(self) -> str:
        label = f"b{self.next_label}"
        self.next_label += 1
        return label

    def end_block(self, terminator: Terminator, next_label: str = "") -> None:
        self.blocks.append(BasicBlock(self.label, tuple(self.instructions), terminator))
        self.instructions.clear()
        self.label = next_label

    def jump(self, target: str, next_label: str) -> None:
        self.end_block(Terminator("jump", targets=(target,)), next_label)

    def emit(
        self,
        op: str,
        args: tuple[Operand, ...],
        types: tuple[str, ...],
        *,
        callee: str | None = None,
    ) -> tuple[Location, ...]:
        outputs = []
        for type_name in types:
            outputs.append(Location(f"t{self.next_temp}", type_name, temporary=True))
            self.next_temp += 1
        defs = tuple(outputs)
        self.instructions.append(Instruction(op, defs, args, callee=callee))
        return defs

    def store(self, name: str, value: Operand) -> None:
        self.instructions.append(Instruction("mov", (self.slots[name],), (value,)))

    def lower(self) -> FunctionIR:
        function = self.function
        self.statement(function.body)
        results = tuple(self.slots[variable.name] for variable in function.returns)
        self.end_block(Terminator("return", results))
        return FunctionIR(
            function.name,
            tuple(self.slots[variable.name] for variable in function.params),
            results,
            tuple(self.slots[variable.name] for variable in function.uses),
            tuple(self.blocks),
            function.requires,
            function.ensures,
        )

    def call(self, call: ast.FunctionCall) -> tuple[Location, ...]:
        args = tuple(self.expression(arg) for arg in call.args)
        if call.name == "length":
            return self.emit("length", args, ("int",))
        inferred = call.inferred_type
        types = inferred.elements if isinstance(inferred, ast.TupleType) else (inferred,)
        return self.emit("call", args, tuple(map(_type_name, types)), callee=call.name)

    def expression(self, expr: ast.Expr) -> Operand:
        if isinstance(expr, ast.IntLiteral):
            return Constant(int32(expr.value))
        if isinstance(expr, ast.BoolLiteral):
            return Constant(expr.value)
        if isinstance(expr, ast.VarRef):
            return self.slots[expr.name]
        if isinstance(expr, ast.FunctionCall):
            result, = self.call(expr)
            return result
        if isinstance(expr, ast.ArrayAccess):
            index = self.expression(expr.index)
            result, = self.emit("get", (self.slots[expr.array], index), ("int",))
            return result
        if isinstance(expr, ast.UnaryOp):
            result, = self.emit("neg", (self.expression(expr.operand),), ("int",))
            return result
        if isinstance(expr, ast.BinaryOp):
            args = (self.expression(expr.left), self.expression(expr.right))
            result, = self.emit(expr.op, args, (_type_name(expr.inferred_type),))
            return result
        raise TypeError(f"Unsupported expression {type(expr).__name__}")

    def branch(self, condition: ast.Condition, yes: str, no: str, next_label: str) -> None:
        if isinstance(condition, ast.NotCond):
            self.branch(condition.operand, no, yes, next_label)
            return
        if isinstance(condition, ast.BinaryLogical):
            rhs = self.new_label()
            left_targets = {"and": (rhs, no), "or": (yes, rhs), "->": (rhs, yes)}
            left_yes, left_no = left_targets[condition.op]
            self.branch(condition.left, left_yes, left_no, rhs)
            self.branch(condition.right, yes, no, next_label)
            return
        if isinstance(condition, ast.BoolConst):
            value = Constant(condition.value)
        elif isinstance(condition, ast.Comparison):
            args = (self.expression(condition.left), self.expression(condition.right))
            value, = self.emit(condition.op, args, ("bool",))
        else:
            raise TypeError(f"Unsupported condition {type(condition).__name__}")
        self.end_block(Terminator("branch", (value,), (yes, no)), next_label)

    def annotation(self, op: str, predicate: ast.Predicate) -> None:
        # Conservatively keep slot values observable at verification annotations.
        self.instructions.append(Instruction(op, args=tuple(self.slots.values()), predicate=predicate))

    def statement(self, statement: ast.Statement) -> None:
        if isinstance(statement, ast.BlockStatement):
            for child in statement.statements:
                self.statement(child)
        elif isinstance(statement, ast.Assignment):
            self.store(statement.var_name, self.expression(statement.value))
        elif isinstance(statement, ast.ArrayUpdate):
            array = self.slots[statement.array_name]
            index = self.expression(statement.index)
            value = self.expression(statement.value)
            updated, = self.emit("set", (array, index, value), ("int[]",))
            self.store(statement.array_name, updated)
        elif isinstance(statement, ast.TupleAssignment):
            outputs = self.call(statement.call)
            for name, value in zip(statement.var_names, outputs, strict=True):
                self.store(name, value)
        elif isinstance(statement, ast.IfStatement):
            yes, join = self.new_label(), self.new_label()
            no = self.new_label() if statement.else_stmt is not None else join
            self.branch(statement.condition, yes, no, yes)
            self.statement(statement.then_stmt)
            self.jump(join, no)
            if statement.else_stmt is not None:
                self.statement(statement.else_stmt)
                self.jump(join, join)
        elif isinstance(statement, ast.WhileStatement):
            header, body, exit_label = self.new_label(), self.new_label(), self.new_label()
            self.jump(header, header)
            if statement.invariant is not None:
                self.annotation("invariant", statement.invariant)
            self.branch(statement.condition, body, exit_label, body)
            self.statement(statement.body)
            self.jump(header, exit_label)
        elif isinstance(statement, ast.AssertStatement):
            self.annotation("assert", statement.condition)
        elif isinstance(statement, ast.AssumeStatement):
            self.annotation("assume", statement.condition)
        else:
            raise TypeError(f"Unsupported statement {type(statement).__name__}")
