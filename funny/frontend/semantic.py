from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from funny.frontend.ast_nodes import (
    ArrayAccess,
    ArrayUpdate,
    AssertStatement,
    Assignment,
    AssumeStatement,
    BinaryLogical,
    BinaryOp,
    BoolConst,
    BoolLiteral,
    BoolType,
    BlockStatement,
    Comparison,
    Expr,
    FormulaDef,
    FormulaRef,
    FunctionCall,
    FunctionDef,
    IfStatement,
    IntArrayType,
    IntLiteral,
    IntType,
    Module,
    NotCond,
    Position,
    Predicate,
    PredicateBinary,
    PredicateBoolConst,
    PredicateComparison,
    PredicateNot,
    Quantifier,
    Statement,
    TupleAssignment,
    Type,
    TupleType,
    UnaryOp,
    VarDef,
    VarRef,
    WhileStatement,
)


@dataclass
class SemanticDiagnostic:
    message: str
    pos: Position

    def __str__(self) -> str:
        return f"{self.pos}: {self.message}"


@dataclass
class FunctionSignature:
    params: List[Type]
    returns: List[Type]


@dataclass
class FormulaSignature:
    params: List[Type]


@dataclass
class Symbol:
    var_type: Optional[Type]
    definition: VarDef
    readonly: bool = False


class Scope:
    def __init__(self, parent: Optional["Scope"] = None):
        self.parent = parent
        self.symbols: Dict[str, Symbol] = {}

    def define(self, name: str, symbol: Symbol) -> bool:
        if name in self.symbols:
            return False
        self.symbols[name] = symbol
        return True

    def lookup(self, name: str) -> Optional[Symbol]:
        if name in self.symbols:
            return self.symbols[name]
        if self.parent is not None:
            return self.parent.lookup(name)#рекурсивно в родительских областях
        return None


class SemanticAnalyzer:
    def __init__(self):
        self.errors: List[SemanticDiagnostic] = []
        self.functions: Dict[str, FunctionSignature] = {}
        self.formulas: Dict[str, FormulaSignature] = {}

    def analyze(self, module: Module) -> List[SemanticDiagnostic]:
        self.errors = []
        self.functions = {}
        self.formulas = {}
        self._collect_signatures(module)

        for formula in module.formulas:
            self._check_formula(formula)
        for function in module.functions:
            self._check_function(function)
        return self.errors

    def _error(self, message: str, pos: Position) -> None:
        self.errors.append(SemanticDiagnostic(message=message, pos=pos))

    @staticmethod
    def _is_same_type(left: Type, right: Type) -> bool:
        return left == right

    def _collect_signatures(self, module: Module) -> None:
        for function in module.functions:
            if function.name in self.functions:
                self._error(f"Function '{function.name}' is declared more than once", function.pos)
                continue
            self.functions[function.name] = FunctionSignature(
                params=[p.var_type for p in function.params],
                returns=[r.var_type for r in function.returns],
            )

        for formula in module.formulas:
            if formula.name in self.formulas:
                self._error(f"Formula '{formula.name}' is declared more than once", formula.pos)
                continue
            self.formulas[formula.name] = FormulaSignature(
                params=[p.var_type for p in formula.params],
            )

    def _declare(self, scope: Scope, definition: VarDef, readonly: bool = False) -> None:
        symbol = Symbol(
            var_type=definition.var_type,
            definition=definition,
            readonly=readonly,
        )
        if not scope.define(definition.name, symbol):
            self._error(f"Variable '{definition.name}' is declared more than once in this scope", definition.pos)

    def _check_formula(self, formula: FormulaDef) -> None:
        scope = Scope()
        for param in formula.params:
            self._declare(scope, param)
        self._check_predicate(formula.body, scope)

    def _check_function(self, function: FunctionDef) -> None:
        scope = Scope()
        for param in function.params:
            self._declare(scope, param, readonly=True)
        for result in function.returns:
            self._declare(scope, result)
        for local in function.uses:
            self._declare(scope, local)

        requires_scope = Scope()
        for param in function.params:
            symbol = scope.lookup(param.name)
            if symbol is not None:
                requires_scope.define(param.name, symbol)

        if function.requires is not None:
            self._check_predicate(function.requires, requires_scope)
        self._check_statement(function.body, scope)
        if function.ensures is not None:
            ensures_scope = Scope()
            for definition in [*function.params, *function.returns]:
                symbol = scope.lookup(definition.name)
                if symbol is not None:
                    ensures_scope.define(definition.name, symbol)
            self._check_predicate(function.ensures, ensures_scope)
        for local in function.uses:
            symbol = scope.lookup(local.name)
            if symbol is not None and symbol.var_type is None:
                self._error(
                    f"Cannot infer type of local variable '{local.name}'",
                    local.pos,
                )

    def _check_statement(self, statement: Statement, scope: Scope) -> None:
        if isinstance(statement, Assignment):#x = expr
            errors_before = len(self.errors)
            value_type = self._check_expr(statement.value, scope)
            can_infer = value_type is not None and len(self.errors) == errors_before
            self._assign(
                statement.var_name,
                value_type,
                statement.pos,
                scope,
                can_infer=can_infer,
            )
        elif isinstance(statement, ArrayUpdate):#a[i] = v
            array_symbol = self._lookup(statement.array_name, statement.pos, scope)
            errors_before = len(self.errors)
            index_type = self._check_expr(statement.index, scope)
            self._expect_type(index_type, IntType(), statement.index.pos, "Array index")
            value_type = self._check_expr(statement.value, scope)
            if array_symbol is not None:
                can_infer_array = (
                    array_symbol.var_type is None
                    and isinstance(index_type, IntType)
                    and isinstance(value_type, IntType)
                    and len(self.errors) == errors_before
                )
                if can_infer_array:
                    array_symbol.var_type = IntArrayType()
                    array_symbol.definition.var_type = array_symbol.var_type
                elif (
                    array_symbol.var_type is not None
                    and not isinstance(array_symbol.var_type, IntArrayType)
                ):
                    self._error(
                        f"Cannot index '{statement.array_name}': expected int[], "
                        f"got {array_symbol.var_type}",
                        statement.pos,
                    )
                if array_symbol.readonly:
                    self._error(
                        f"Cannot modify read-only parameter '{statement.array_name}'",
                        statement.pos,
                    )
            self._expect_type(value_type, IntType(), statement.value.pos, "Array element")
        elif isinstance(statement, TupleAssignment):#x, y = f(args)
            errors_before = len(self.errors)
            arg_types = self._check_call_arguments(statement.call, scope)
            signature = self.functions.get(statement.call.name)
            if statement.call.name == "length":
                return_types = [IntType()]
                self._check_arguments(
                    statement.call.name, arg_types, [IntArrayType()], statement.call.pos
                )
            elif signature is None:
                self._error(f"Unknown function '{statement.call.name}'", statement.call.pos)
                for name in statement.var_names:
                    self._lookup(name, statement.pos, scope)
                return
            else:
                return_types = signature.returns
                self._check_arguments(
                    statement.call.name, arg_types, signature.params, statement.call.pos
                )
            if len(statement.var_names) != len(return_types):
                self._error(
                    f"Function '{statement.call.name}' returns {len(return_types)} value(s), "
                    f"but tuple assignment has {len(statement.var_names)} target(s)",
                    statement.pos,
                )
            statement.call.inferred_type = (
                return_types[0]
                if len(return_types) == 1
                else TupleType(list(return_types))
            )
            targets = [self._lookup(name, statement.pos, scope) for name in statement.var_names]
            pending = {}
            for name, target, result_type in zip(statement.var_names, targets, return_types):
                if target is None:
                    continue
                self._assign_symbol(name, target, result_type, statement.pos, can_infer=False)
                if target.var_type is None:
                    previous = pending.setdefault(name, (target, result_type))[1]
                    if previous != result_type:
                        self._error(
                            f"Conflicting inferred types for '{name}': {previous} and {result_type}",
                            statement.pos,
                        )
            if len(self.errors) == errors_before:
                for name, (target, result_type) in pending.items():
                    self._assign_symbol(name, target, result_type, statement.pos)
        elif isinstance(statement, IfStatement):
            self._check_condition(statement.condition, scope)
            self._check_statement(statement.then_stmt, scope)
            if statement.else_stmt is not None:
                self._check_statement(statement.else_stmt, scope)
        elif isinstance(statement, WhileStatement):
            self._check_condition(statement.condition, scope)
            if statement.invariant is not None:
                self._check_predicate(statement.invariant, scope)
            self._check_statement(statement.body, scope)
        elif isinstance(statement, BlockStatement):
            for child in statement.statements:
                self._check_statement(child, scope)
        elif isinstance(statement, (AssertStatement, AssumeStatement)):
            self._check_predicate(statement.condition, scope)

    def _lookup(self, name: str, pos: Position, scope: Scope) -> Optional[Symbol]:
        symbol = scope.lookup(name)
        if symbol is None:
            self._error(f"Unknown variable '{name}'", pos)
        return symbol

    def _assign(
        self,
        name: str,
        value_type: Optional[Type],
        pos: Position,
        scope: Scope,
        can_infer: bool = True,
    ) -> None:
        symbol = self._lookup(name, pos, scope)
        if symbol is not None:
            self._assign_symbol(name, symbol, value_type, pos, can_infer=can_infer)

    def _assign_symbol(
        self,
        name: str,
        symbol: Symbol,
        value_type: Optional[Type],
        pos: Position,
        can_infer: bool = True,
    ) -> None:
        if symbol.readonly:
            self._error(f"Cannot assign to read-only parameter '{name}'", pos)
            return
        if value_type is None:
            return
        if symbol.var_type is None:
            if can_infer:
                symbol.var_type = value_type
                symbol.definition.var_type = value_type
            return
        if not self._is_same_type(symbol.var_type, value_type):
            self._error(
                f"Cannot assign {value_type} to '{name}' of type {symbol.var_type}",
                pos,
            )

    def _check_condition(self, condition, scope: Scope) -> None:
        if isinstance(condition, BoolConst):
            return
        if isinstance(condition, Comparison):
            self._check_comparison(condition.op, condition.left, condition.right, condition.pos, scope)
        elif isinstance(condition, NotCond):
            self._check_condition(condition.operand, scope)
        elif isinstance(condition, BinaryLogical):
            self._check_condition(condition.left, scope)
            self._check_condition(condition.right, scope)

    def _check_predicate(self, predicate: Predicate, scope: Scope) -> None:
        if isinstance(predicate, PredicateBoolConst):
            return
        if isinstance(predicate, PredicateComparison):
            self._check_comparison(predicate.op, predicate.left, predicate.right, predicate.pos, scope)
        elif isinstance(predicate, PredicateNot):
            self._check_predicate(predicate.operand, scope)
        elif isinstance(predicate, PredicateBinary):
            self._check_predicate(predicate.left, scope)
            self._check_predicate(predicate.right, scope)
        elif isinstance(predicate, Quantifier):
            nested = Scope(scope)
            if scope.lookup(predicate.var_def.name) is not None:
                self._error(
                    f"Quantifier variable '{predicate.var_def.name}' is already declared",
                    predicate.var_def.pos,
                )
            self._declare(nested, predicate.var_def)
            self._check_predicate(predicate.body, nested)
        elif isinstance(predicate, FormulaRef):
            arg_types = self._check_call_arguments(predicate, scope)
            signature = self.formulas.get(predicate.name)
            if signature is None:
                self._error(f"Unknown formula '{predicate.name}'", predicate.pos)
            else:
                self._check_arguments(predicate.name, arg_types, signature.params, predicate.pos)

    def _check_comparison(
        self, op: str, left: Expr, right: Expr, pos: Position, scope: Scope
    ) -> None:
        left_type = self._check_expr(left, scope)
        right_type = self._check_expr(right, scope)
        if left_type is None or right_type is None:
            return
        if op in ("<", ">", "<=", ">="):
            self._expect_type(left_type, IntType(), left.pos, f"Left operand of '{op}'")
            self._expect_type(right_type, IntType(), right.pos, f"Right operand of '{op}'")
        elif not self._is_same_type(left_type, right_type):
            self._error(
                f"Operands of '{op}' must have the same type, got {left_type} and {right_type}",
                pos,
            )
        elif isinstance(left_type, IntArrayType):
            self._error(f"Operator '{op}' does not support int[] operands", pos)

    def _check_expr(self, expr: Expr, scope: Scope) -> Optional[Type]:
        result: Optional[Type]
        if isinstance(expr, IntLiteral):
            result = IntType()
        elif isinstance(expr, BoolLiteral):
            result = BoolType()
        elif isinstance(expr, VarRef):
            symbol = self._lookup(expr.name, expr.pos, scope)
            result = symbol.var_type if symbol is not None else None
            if symbol is not None and result is None:
                self._error(
                    f"Cannot infer type of local variable '{expr.name}' before assignment",
                    expr.pos,
                )
        elif isinstance(expr, UnaryOp):
            operand_type = self._check_expr(expr.operand, scope)
            self._expect_type(operand_type, IntType(), expr.pos, "Unary '-' operand")
            result = IntType() if isinstance(operand_type, IntType) else None
        elif isinstance(expr, BinaryOp):
            left_type = self._check_expr(expr.left, scope)
            right_type = self._check_expr(expr.right, scope)
            self._expect_type(left_type, IntType(), expr.left.pos, f"Left operand of '{expr.op}'")
            self._expect_type(right_type, IntType(), expr.right.pos, f"Right operand of '{expr.op}'")
            result = (
                IntType()
                if isinstance(left_type, IntType) and isinstance(right_type, IntType)
                else None
            )
        elif isinstance(expr, ArrayAccess):
            array_symbol = self._lookup(expr.array, expr.pos, scope)
            index_type = self._check_expr(expr.index, scope)
            self._expect_type(index_type, IntType(), expr.index.pos, "Array index")
            result = (
                IntType()
                if array_symbol is not None and isinstance(array_symbol.var_type, IntArrayType)
                else None
            )
            if (
                array_symbol is not None
                and not isinstance(array_symbol.var_type, IntArrayType)
            ):
                self._error(
                    f"Cannot index '{expr.array}': expected int[], got {array_symbol.var_type}",
                    expr.pos,
                )
        elif isinstance(expr, FunctionCall):
            arg_types = self._check_call_arguments(expr, scope)
            if expr.name == "length":
                expected = [IntArrayType()]
                self._check_arguments(expr.name, arg_types, expected, expr.pos)
                result = IntType()
            else:
                signature = self.functions.get(expr.name)
                if signature is None:
                    self._error(f"Unknown function '{expr.name}'", expr.pos)
                    result = None
                else:
                    self._check_arguments(expr.name, arg_types, signature.params, expr.pos)
                    if len(signature.returns) != 1:
                        self._error(
                            f"Function '{expr.name}' returns {len(signature.returns)} value(s); "
                            "use tuple assignment in this context",
                            expr.pos,
                        )
                        result = None
                    else:
                        result = signature.returns[0]
        else:
            result = None

        expr.inferred_type = result
        return result

    def _check_call_arguments(self, call, scope: Scope) -> List[Optional[Type]]:
        return [self._check_expr(argument, scope) for argument in call.args]

    def _check_arguments(
        self,
        name: str,
        actual: Sequence[Optional[Type]],
        expected: Sequence[Type],
        pos: Position,
    ) -> None:
        if len(actual) != len(expected):
            self._error(
                f"'{name}' expects {len(expected)} argument(s), got {len(actual)}",
                pos,
            )
        for index, (actual_type, expected_type) in enumerate(zip(actual, expected), start=1):
            if actual_type is not None and not self._is_same_type(actual_type, expected_type):
                self._error(
                    f"Argument {index} of '{name}' has type {actual_type}; "
                    f"expected {expected_type}",
                    pos,
                )

    def _expect_type(
        self, actual: Optional[Type], expected: Type, pos: Position, context: str
    ) -> None:
        if actual is not None and not self._is_same_type(actual, expected):
            self._error(f"{context} must have type {expected}, got {actual}", pos)


def analyze(module: Module) -> List[SemanticDiagnostic]:
    return SemanticAnalyzer().analyze(module)
