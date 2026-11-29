from typing import List, Optional
from funny.frontend.ast_nodes import *

class ParseError(Exception):
    def __init__(
        self,
        message: str,
        pos: Optional[Position] = None,
        errors: Optional[List["ParseError"]] = None,
    ):
        self.message = message
        self.pos = pos
        self.errors = errors if errors is not None else [self]
        super().__init__(f"{message} at {pos}" if pos else message)

    def __str__(self):
        if self.errors and not (len(self.errors) == 1 and self.errors[0] is self):
            return "\n".join(str(error) for error in self.errors)
        return super().__str__()


COMPARISONS = {
    'EQ': '==', 'NEQ': '!=', 'LEQ': '<=', 'GEQ': '>=', 'LT': '<', 'GT': '>',
}
EXPR_CONTINUATIONS = COMPARISONS.keys() | {'PLUS', 'MINUS', 'TIMES', 'DIVIDE'}


class Parser:
    def __init__(self, tokens: List[dict]):
        self.tokens = tokens
        self.pos = 0
        self.errors: List[ParseError] = []
        self.closing_parens = {}
        openings = []
        for index, token in enumerate(tokens):
            if token['type'] == 'LPAREN':
                openings.append(index)
            elif token['type'] == 'RPAREN' and openings:
                self.closing_parens[openings.pop()] = index

    def _after_parens(self, opening: int) -> Optional[str]:
        closing = self.closing_parens.get(opening)
        if closing is not None and closing + 1 < len(self.tokens):
            return self.tokens[closing + 1]['type']
        return None

    def _at_declaration(self) -> bool:
        return self.match('FUNCTION') or (
            self.match('IDENT')
            and self._after_parens(self.pos + 1) in ('REQUIRES', 'RETURNS', 'ARROW_DOUBLE')
        )

    def current_token(self) -> Optional[dict]:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def peek_type(self) -> Optional[str]:
        tok = self.current_token()
        return tok['type'] if tok else None

    def current_pos(self) -> Position:
        tok = self.current_token()
        if tok:
            return Position(tok['line'], tok['column'])
        eof_position = getattr(self.tokens, 'eof_position', None)
        if eof_position is not None:
            return Position(*eof_position)
        if self.tokens:
            last = self.tokens[-1]
            return Position(last['line'], last['column'] + len(last['value']))
        return Position(1, 1)

    def consume(self, expected_type: str) -> dict:
        tok = self.current_token()
        if not tok:
            raise ParseError(f"Expected {expected_type} but got EOF", self.current_pos())
        if tok['type'] != expected_type:
            raise ParseError(
                f"Expected {expected_type} but got {tok['type']} ('{tok['value']}')",
                Position(tok['line'], tok['column'])
            )
        self.pos += 1
        return tok

    def match(self, token_type: str) -> bool:
        return self.peek_type() == token_type

    def accept(self, token_type: str) -> Optional[dict]:
        if self.match(token_type):
            tok = self.current_token()
            self.pos += 1
            return tok
        return None
    # Module parsing

    def parse_module(self) -> Module:
        functions = []
        formulas = []
        while self.current_token():
            start = self.pos
            try:
                pos = self.current_pos()
                explicit_function = self.accept('FUNCTION') is not None
                name = self.consume('IDENT')['value']
                self.consume('LPAREN')
                params = self.parse_var_def_list()
                self.consume('RPAREN')
                if not explicit_function and self.accept('ARROW_DOUBLE'):
                    formulas.append(FormulaDef(name, params, self.parse_predicate(), pos))
                else:
                    functions.append(self.parse_function_body(name, params, pos))
            except ParseError as error:
                self.errors.append(error)
                self._synchronize_module(start)
                if self.pos <= start and self.current_token():
                    self.pos += 1
        if self.errors:
            raise ParseError(
                "Multiple syntax errors",
                errors=self.errors,
            )
        return Module(functions=functions, formulas=formulas)

    def _synchronize_module(self, start: int) -> None:
        self.pos = max(self.pos, start + 1)
        while self.current_token():
            if self._at_declaration():
                return
            self.pos += 1

    def _synchronize_statement(self) -> None:
        while self.current_token():
            if self.match('SEMICOLON'):
                self.pos += 1
                return
            if self.match('RBRACE') or self._at_declaration():
                return
            self.pos += 1

    # Function and Formula definitions

    def parse_function_body(self, name: str, params: List[VarDef], pos: Position) -> FunctionDef:
        requires = None
        if self.accept('REQUIRES'):
            requires = self.parse_predicate()

        self.consume('RETURNS')
        returns = self.parse_var_def_list_nonempty()

        ensures = None
        if self.accept('ENSURES'):
            ensures = self.parse_predicate()
        uses = []
        if self.accept('USES'):
            uses = self.parse_var_def_list_nonempty(allow_untyped=True)

        body = self.parse_statement()

        return FunctionDef(
            name=name,
            params=params,
            returns=returns,
            requires=requires,
            ensures=ensures,
            uses=uses,
            body=body,
            pos=pos
        )

    def parse_var_def_list(self) -> List[VarDef]:
        var_defs = []
        if self.match('IDENT'):
            var_defs.append(self.parse_var_def())
            while self.accept('COMMA'):
                var_defs.append(self.parse_var_def())
        return var_defs

    def parse_var_def_list_nonempty(self, allow_untyped: bool = False) -> List[VarDef]:
        parse_var_def = self.parse_local_var_def if allow_untyped else self.parse_var_def
        var_defs = [parse_var_def()]
        while self.accept('COMMA'):
            var_defs.append(parse_var_def())
        return var_defs

    def parse_var_def(self) -> VarDef:
        pos = self.current_pos()
        name_tok = self.consume('IDENT')
        name = name_tok['value']
        self.consume('COLON')
        var_type = self.parse_type()
        return VarDef(name=name, var_type=var_type, pos=pos)

    def parse_local_var_def(self) -> VarDef:
        pos = self.current_pos()
        name = self.consume('IDENT')['value']
        var_type = self.parse_type() if self.accept('COLON') else None
        return VarDef(name=name, var_type=var_type, pos=pos)

    def parse_type(self) -> Type:
        int_tok = self.consume('IDENT')
        if int_tok['value'] != 'int':
            raise ParseError(f"Expected type 'int' or 'int[]', got '{int_tok['value']}'",
                           Position(int_tok['line'], int_tok['column']))

        if self.accept('LBRACKET'):
            self.consume('RBRACKET')
            return IntArrayType()
        return IntType()
    # Statements

    def parse_statement(self) -> Statement:
        pos = self.current_pos()

        if self.match('LBRACE'):
            return self.parse_block()
        elif self.match('IF'):
            return self.parse_if()
        elif self.match('WHILE'):
            return self.parse_while()
        elif self.match('ASSERT'):
            return self.parse_assert()
        elif self.match('ASSUME'):
            return self.parse_assume()
        elif self.match('IDENT'):
            return self.parse_assignment()
        else:
            raise ParseError(f"Expected statement, got {self.peek_type()}", pos)

    def parse_assignment(self) -> Statement:
        pos = self.current_pos()
        first_name = self.consume('IDENT')['value']
        if self.match('LBRACKET'):
            self.consume('LBRACKET')
            index = self.parse_expr()
            self.consume('RBRACKET')
            self.consume('ASSIGN')
            value = self.parse_expr()
            self.consume('SEMICOLON')
            return ArrayUpdate(array_name=first_name, index=index, value=value, pos=pos)

        elif self.match('COMMA'):
            var_names = [first_name]
            while self.accept('COMMA'):
                var_names.append(self.consume('IDENT')['value'])
            self.consume('ASSIGN')
            call = self.parse_function_call_expr()
            self.consume('SEMICOLON')
            if not isinstance(call, FunctionCall):
                raise ParseError("Tuple assignment requires function call on right side", pos)
            return TupleAssignment(var_names=var_names, call=call, pos=pos)

        elif self.match('ASSIGN'):
            self.consume('ASSIGN')
            value = self.parse_expr()
            self.consume('SEMICOLON')
            return Assignment(var_name=first_name, value=value, pos=pos)

        else:
            raise ParseError(f"Expected '=', ',', or '[' after identifier in assignment", pos)

    def parse_if(self) -> IfStatement:
        pos = self.current_pos()
        self.consume('IF')
        self.consume('LPAREN')
        cond = self.parse_condition()
        self.consume('RPAREN')
        then_stmt = self.parse_statement()
        else_stmt = None
        if self.accept('ELSE'):
            else_stmt = self.parse_statement()

        return IfStatement(condition=cond, then_stmt=then_stmt, else_stmt=else_stmt, pos=pos)

    def parse_while(self) -> WhileStatement:
        pos = self.current_pos()
        self.consume('WHILE')
        self.consume('LPAREN')
        cond = self.parse_condition()
        self.consume('RPAREN')

        invariant = None
        if self.accept('INVARIANT'):
            invariant = self.parse_predicate()
        body = self.parse_statement()
        return WhileStatement(condition=cond, invariant=invariant, body=body, pos=pos)

    def parse_block(self) -> BlockStatement:
        pos = self.current_pos()
        self.consume('LBRACE')
        statements = []
        while not self.match('RBRACE'):
            if not self.current_token():
                raise ParseError(
                    f"Unclosed block (expected '}}'), opened at {pos}", self.current_pos()
                )
            if self._at_declaration():
                raise ParseError("Unclosed block (expected '}')", pos)
            start = self.pos
            try:
                statements.append(self.parse_statement())
            except ParseError as error:
                self.errors.append(error)
                self._synchronize_statement()
                if self.pos <= start and self.current_token():
                    self.pos += 1
        self.consume('RBRACE')
        return BlockStatement(statements=statements, pos=pos)

    def parse_assert(self) -> AssertStatement:
        pos = self.current_pos()
        self.consume('ASSERT')
        cond = self.parse_predicate()
        self.consume('SEMICOLON')
        return AssertStatement(condition=cond, pos=pos)

    def parse_assume(self) -> AssumeStatement:
        pos = self.current_pos()
        self.consume('ASSUME')
        cond = self.parse_predicate()
        self.consume('SEMICOLON')
        return AssumeStatement(condition=cond, pos=pos)
    # Expressions

    def parse_expr(self) -> Expr:
        return self.parse_additive()

    def parse_additive(self) -> Expr:
        left = self.parse_multiplicative()
        while self.match('PLUS') or self.match('MINUS'):
            op_tok = self.current_token()
            op = op_tok['value']
            pos = Position(op_tok['line'], op_tok['column'])
            self.pos += 1
            right = self.parse_multiplicative()
            left = BinaryOp(op=op, left=left, right=right, pos=pos)
        return left

    def parse_multiplicative(self) -> Expr:
        left = self.parse_unary()
        while self.match('TIMES') or self.match('DIVIDE'):
            op_tok = self.current_token()
            op = op_tok['value']
            pos = Position(op_tok['line'], op_tok['column'])
            self.pos += 1
            right = self.parse_unary()
            left = BinaryOp(op=op, left=left, right=right, pos=pos)
        return left

    def parse_unary(self) -> Expr:
        if self.match('MINUS'):
            op_tok = self.current_token()
            pos = Position(op_tok['line'], op_tok['column'])
            self.pos += 1
            operand = self.parse_unary()
            return UnaryOp(op='-', operand=operand, pos=pos)
        return self.parse_primary()

    def parse_primary(self) -> Expr:
        pos = self.current_pos()

        if self.match('INT'):
            tok = self.consume('INT')
            return IntLiteral(value=int(tok['value']), pos=Position(tok['line'], tok['column']))
        if self.match('TRUE'):
            tok = self.consume('TRUE')
            return BoolLiteral(value=True, pos=Position(tok['line'], tok['column']))
        if self.match('FALSE'):
            tok = self.consume('FALSE')
            return BoolLiteral(value=False, pos=Position(tok['line'], tok['column']))

        if self.match('LPAREN'):
            self.consume('LPAREN')
            expr = self.parse_expr()
            self.consume('RPAREN')
            return expr
        if self.match('LENGTH'):
            tok = self.consume('LENGTH')
            name = tok['value']
            pos = Position(tok['line'], tok['column'])
            self.consume('LPAREN')
            args = self.parse_expr_list()
            self.consume('RPAREN')
            return FunctionCall(name=name, args=args, pos=pos)
        if self.match('IDENT'):
            return self.parse_ident_expr()

        raise ParseError(f"Unexpected token in expression: {self.peek_type()}", pos)

    def parse_ident_expr(self) -> Expr:
        tok = self.consume('IDENT')
        name = tok['value']
        pos = Position(tok['line'], tok['column'])
        if self.match('LPAREN'):
            self.consume('LPAREN')
            args = self.parse_expr_list()
            self.consume('RPAREN')
            return FunctionCall(name=name, args=args, pos=pos)
        if self.match('LBRACKET'):
            self.consume('LBRACKET')
            index = self.parse_expr()
            self.consume('RBRACKET')
            return ArrayAccess(array=name, index=index, pos=pos)
        return VarRef(name=name, pos=pos)

    def parse_function_call_expr(self) -> FunctionCall:
        tok = self.consume('IDENT')
        name = tok['value']
        pos = Position(tok['line'], tok['column'])
        self.consume('LPAREN')
        args = self.parse_expr_list()
        self.consume('RPAREN')
        return FunctionCall(name=name, args=args, pos=pos)

    def parse_expr_list(self) -> List[Expr]:
        exprs = []
        if not self.match('RPAREN'):
            exprs.append(self.parse_expr())
            while self.accept('COMMA'):
                exprs.append(self.parse_expr())
        return exprs
    # Conditions

    def parse_condition(self) -> Condition:
        return self.parse_implication()

    def parse_implication(self) -> Condition:
        left = self.parse_or()
        if self.match('ARROW'):
            pos = self.current_pos()
            self.consume('ARROW')
            right = self.parse_implication()
            return BinaryLogical(op='->', left=left, right=right, pos=pos)
        return left

    def parse_or(self) -> Condition:
        left = self.parse_and()
        while self.match('OR'):
            pos = self.current_pos()
            self.consume('OR')
            right = self.parse_and()
            left = BinaryLogical(op='or', left=left, right=right, pos=pos)
        return left

    def parse_and(self) -> Condition:
        left = self.parse_not()
        while self.match('AND'):
            pos = self.current_pos()
            self.consume('AND')
            right = self.parse_not()
            left = BinaryLogical(op='and', left=left, right=right, pos=pos)
        return left

    def parse_not(self) -> Condition:
        if self.match('NOT'):
            pos = self.current_pos()
            self.consume('NOT')
            operand = self.parse_not()
            return NotCond(operand=operand, pos=pos)
        return self.parse_condition_primary()

    def parse_condition_primary(self) -> Condition:
        if self.match('LPAREN') and self._after_parens(self.pos) not in EXPR_CONTINUATIONS:
            self.consume('LPAREN')
            condition = self.parse_condition()
            self.consume('RPAREN')
            return condition

        left = self.parse_expr()
        if isinstance(left, BoolLiteral) and self.peek_type() not in COMPARISONS:
            return BoolConst(pos=left.pos, value=left.value)
        op, right = self._parse_comparison_tail()
        return Comparison(pos=left.pos, op=op, left=left, right=right)

    def _parse_comparison_tail(self) -> tuple[str, Expr]:
        op = COMPARISONS.get(self.peek_type())
        if op is None:
            raise ParseError("Expected comparison operator", self.current_pos())
        self.pos += 1
        return op, self.parse_expr()

    #Predicates

    def parse_predicate(self) -> Predicate:
        return self.parse_predicate_implication()

    def parse_predicate_implication(self) -> Predicate:
        left = self.parse_predicate_or()
        if self.match('ARROW'):
            pos = self.current_pos()
            self.consume('ARROW')
            right = self.parse_predicate_implication()
            return PredicateBinary(op='->', left=left, right=right, pos=pos)
        return left

    def parse_predicate_or(self) -> Predicate:
        left = self.parse_predicate_and()
        while self.match('OR'):
            pos = self.current_pos()
            self.consume('OR')
            right = self.parse_predicate_and()
            left = PredicateBinary(op='or', left=left, right=right, pos=pos)
        return left

    def parse_predicate_and(self) -> Predicate:
        left = self.parse_predicate_not()
        while self.match('AND'):
            pos = self.current_pos()
            self.consume('AND')
            right = self.parse_predicate_not()
            left = PredicateBinary(op='and', left=left, right=right, pos=pos)
        return left

    def parse_predicate_not(self) -> Predicate:
        if self.match('NOT'):
            pos = self.current_pos()
            self.consume('NOT')
            operand = self.parse_predicate_not()
            return PredicateNot(operand=operand, pos=pos)
        return self.parse_predicate_primary()

    def parse_predicate_primary(self) -> Predicate:
        if self.match('FORALL') or self.match('EXISTS'):
            return self.parse_quantifier()
        if self.match('LPAREN') and self._after_parens(self.pos) not in EXPR_CONTINUATIONS:
            self.consume('LPAREN')
            predicate = self.parse_predicate()
            self.consume('RPAREN')
            return predicate

        left = self.parse_expr()
        if self.peek_type() not in COMPARISONS:
            if isinstance(left, BoolLiteral):
                return PredicateBoolConst(pos=left.pos, value=left.value)
            if isinstance(left, FunctionCall) and left.name != 'length':
                return FormulaRef(pos=left.pos, name=left.name, args=left.args)
        op, right = self._parse_comparison_tail()
        return PredicateComparison(pos=left.pos, op=op, left=left, right=right)

    def parse_quantifier(self) -> Quantifier:
        pos = self.current_pos()
        if self.match('FORALL'):
            self.consume('FORALL')
            q_type = 'forall'
        else:
            self.consume('EXISTS')
            q_type = 'exists'
        self.consume('LPAREN')
        var_def = self.parse_var_def()
        self.consume('PIPE')
        body = self.parse_predicate()
        self.consume('RPAREN')
        return Quantifier(quantifier_type=q_type, var_def=var_def, body=body, pos=pos)


def parse(tokens: List[dict]) -> Module:
    """Parse tokens into AST"""
    parser = Parser(tokens)
    return parser.parse_module()
