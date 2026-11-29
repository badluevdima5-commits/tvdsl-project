import json
from pathlib import Path

import pytest

from funny.frontend.ast_nodes import BlockStatement, IntArrayType, IntType
from funny.frontend.ast_printer import ast_to_json
from funny.lexer.lexer import build_lexer
from funny.frontend.parser import parse
from funny.frontend.semantic import analyze


@pytest.fixture(scope="module")
def lexer():
    return build_lexer()[0]


def analyze_text(lexer, text):
    module = parse(lexer.tokenize(text))
    return module, analyze(module)


@pytest.mark.parametrize(
    "filename",
    ["array_max.funny", "binary_search.funny", "divmod.funny", "factorial.funny", "gcd.funny"],
)
def test_existing_examples_are_well_typed(lexer, filename):
    source = (Path(__file__).resolve().parents[1] / "examples" / filename).read_text()
    _, diagnostics = analyze_text(lexer, source)
    assert diagnostics == []


def test_annotates_expressions_for_explicitly_typed_locals(lexer):
    module, diagnostics = analyze_text(
        lexer,
        """
        function increment(n: int)
        returns result: int
        uses temporary: int
        {
            temporary = n + 1;
            result = temporary;
        }
        """,
    )

    assert diagnostics == []
    function = module.functions[0]
    assert isinstance(function.body, BlockStatement)
    assignment = function.body.statements[0]
    assert isinstance(function.uses[0].var_type, IntType)
    assert isinstance(assignment.value.inferred_type, IntType)
    binary = assignment.value
    assert isinstance(binary.left.inferred_type, IntType)
    assert isinstance(binary.right.inferred_type, IntType)
    serialized = json.loads(ast_to_json(module))
    assert serialized["functions"][0]["uses"][0]["var_type"]["_type"] == "IntType"


def test_array_and_multiple_return_types_are_checked(lexer):
    module, diagnostics = analyze_text(
        lexer,
        """
        function split(arr: int[], index: int)
        returns left: int, right: int
        {
            left = arr[index];
            right = length(arr);
        }
        function caller(arr: int[], index: int)
        returns a: int, b: int
        {
            a, b = split(arr, index);
        }
        """,
    )

    assert diagnostics == []
    call = module.functions[1].body.statements[0].call
    assert str(call.inferred_type) == "(int, int)"
    assert isinstance(module.functions[0].params[0].var_type, IntArrayType)


def test_collects_name_and_type_errors_with_positions(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function broken(x: int)
        returns result: int
        uses temporary: int
        {
            result = absent + true;
            missing = 1;
            temporary = x;
            temporary = false;
        }
        """,
    )

    messages = [diagnostic.message for diagnostic in diagnostics]
    assert any("Unknown variable 'absent'" in message for message in messages)
    assert any("Unknown variable 'missing'" in message for message in messages)
    assert any("Right operand of '+' must have type int" in message for message in messages)
    assert any("Cannot assign bool to 'temporary' of type int" in message for message in messages)
    assert all(diagnostic.pos.line > 0 and diagnostic.pos.column > 0 for diagnostic in diagnostics)


def test_reports_duplicate_declarations(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function duplicate(x: int, x: int)
        returns result: int, result: int
        {
            result = x;
        }
        function duplicate(value: int)
        returns output: int
        {
            output = value;
        }
        """,
    )

    messages = [diagnostic.message for diagnostic in diagnostics]
    assert any("Variable 'x' is declared more than once" in message for message in messages)
    assert any("Variable 'result' is declared more than once" in message for message in messages)
    assert any("Function 'duplicate' is declared more than once" in message for message in messages)


def test_checks_function_formula_arity_and_scalar_return_context(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        positive(value: int) => value > 0
        function pair(value: int)
        requires positive()
        returns first: int, second: int
        {
            first = value;
            second = value;
        }
        function caller(value: int)
        returns result: int
        {
            result = pair();
            result = pair(value);
        }
        """,
    )

    messages = [diagnostic.message for diagnostic in diagnostics]
    assert any("'positive' expects 1 argument(s), got 0" in message for message in messages)
    assert any("'pair' expects 1 argument(s), got 0" in message for message in messages)
    assert any("returns 2 value(s); use tuple assignment" in message for message in messages)


def test_checks_argument_types_and_array_indices(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function access(values: int[], index: int)
        returns result: int
        {
            result = values[index];
        }
        function caller(values: int[], index: int)
        returns result: int
        {
            result = access(index, values);
        }
        """,
    )

    messages = [diagnostic.message for diagnostic in diagnostics]
    assert any("Argument 1 of 'access' has type int; expected int[]" in message for message in messages)
    assert any("Argument 2 of 'access' has type int[]; expected int" in message for message in messages)


@pytest.mark.parametrize(
    ("params", "returns", "body", "parameter_name"),
    [
        ("x: int", "r: int", "x = 1; r = 0;", "x"),
        ("a: int[]", "r: int", "a[0] = 1; r = 0;", "a"),
        ("a: int[], b: int[]", "r: int", "a = b; r = 0;", "a"),
    ],
)
def test_parameters_are_read_only_for_assignment_and_array_updates(
    lexer, params, returns, body, parameter_name
):
    _, diagnostics = analyze_text(
        lexer,
        f"""
        function modify({params})
        returns {returns}
        {{
            {body}
        }}
        """,
    )

    assert any(
        f"read-only parameter '{parameter_name}'" in item.message
        for item in diagnostics
    )


def test_tuple_assignment_cannot_write_to_parameter(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function values()
        returns first: int, second: int
        {
            first = 1;
            second = 2;
        }
        function modify(x: int)
        returns result: int
        {
            x, result = values();
        }
        """,
    )

    assert any(
        "Cannot assign to read-only parameter 'x'" in item.message
        for item in diagnostics
    )


def test_requires_and_ensures_use_their_declared_scopes(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function scoped(x: int)
        requires x >= 0 and result >= 0 and local >= 0
        returns result: int
        ensures x <= result and result >= 0 and local >= 0
        uses local: int
        {
            result = x;
            local = x;
        }
        """,
    )

    unknown_names = [
        item.message for item in diagnostics if item.message.startswith("Unknown variable")
    ]
    assert unknown_names == [
        "Unknown variable 'result'",
        "Unknown variable 'local'",
        "Unknown variable 'local'",
    ]


def test_infers_local_type_from_first_valid_assignment(lexer):
    module, diagnostics = analyze_text(
        lexer,
        """
        function inferType(value: int)
        returns result: int
        uses local
        {
            local = value + 1;
            result = local;
        }
        """,
    )

    assert diagnostics == []
    assert isinstance(module.functions[0].uses[0].var_type, IntType)


def test_infers_local_types_from_tuple_assignment(lexer):
    module, diagnostics = analyze_text(
        lexer,
        """
        function pair()
        returns first: int, second: int
        {
            first = 1;
            second = 2;
        }
        function caller()
        returns result: int
        uses left, right
        {
            left, right = pair();
            result = left + right;
        }
        """,
    )

    assert diagnostics == []
    assert all(isinstance(local.var_type, IntType) for local in module.functions[1].uses)


def test_reports_conflicting_local_assignment_types(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function conflict()
        returns result: int
        uses local
        {
            local = 1;
            local = true;
            result = 0;
        }
        """,
    )

    assert any(
        "Cannot assign bool to 'local' of type int" in item.message
        for item in diagnostics
    )


@pytest.mark.parametrize(
    "body",
    [
        "result = local; local = 1;",
        "result = 1;",
    ],
)
def test_reports_locals_whose_type_cannot_be_inferred(lexer, body):
    _, diagnostics = analyze_text(
        lexer,
        f"""
        function cannotInfer()
        returns result: int
        uses local
        {{
            {body}
        }}
        """,
    )

    messages = [item.message for item in diagnostics]
    assert any("Cannot infer type of local variable 'local'" in message for message in messages)


def test_invalid_assignment_does_not_infer_local_type(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function invalidAssignment()
        returns result: int
        uses local
        {
            local = absent;
            result = 0;
        }
        """,
    )

    messages = [item.message for item in diagnostics]
    assert any("Unknown variable 'absent'" in message for message in messages)
    assert any("Cannot infer type of local variable 'local'" in message for message in messages)


def test_infers_array_local_type_from_array_update(lexer):
    module, diagnostics = analyze_text(
        lexer,
        """
        function initialize()
        returns result: int
        uses values
        {
            values[0] = 42;
            result = length(values);
        }
        """,
    )

    assert diagnostics == []
    assert isinstance(module.functions[0].uses[0].var_type, IntArrayType)


def test_quantifier_variable_cannot_shadow_parameter(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function shadow(i: int)
        requires forall(i: int | i >= 0)
        returns result: int
        {
            result = i;
        }
        """,
    )

    assert any(
        "Quantifier variable 'i' is already declared" in item.message
        for item in diagnostics
    )


def test_assert_assume_predicates_are_semantically_checked(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        positive(x: int) => x > 0
        function check(x: int)
        returns result: int
        {
            assert positive(x);
            assume forall(i: int | i >= 0);
            result = 0;
        }
        """,
    )

    assert diagnostics == []


def test_unknown_formula_and_function_are_reported(lexer):
    _, diagnostics = analyze_text(
        lexer,
        """
        function caller(value: int)
        requires absentFormula(value)
        returns result: int
        {
            result = absentFunction(value);
            result, absentTarget = absentTuple();
        }
        """,
    )

    messages = [diagnostic.message for diagnostic in diagnostics]
    assert any("Unknown formula 'absentFormula'" in message for message in messages)
    assert any("Unknown function 'absentFunction'" in message for message in messages)
    assert any("Unknown function 'absentTuple'" in message for message in messages)
    assert any("Unknown variable 'absentTarget'" in message for message in messages)


@pytest.mark.parametrize("target", ["absent", "parameter", "array"])
def test_invalid_tuple_assignment_does_not_infer_other_targets(lexer, target):
    module, diagnostics = analyze_text(
        lexer,
        f"""
        pair() returns a: int, b: int {{ a = 1; b = 2; }}
        caller(parameter: int) returns r: int uses local, array: int[] {{
            local, {target} = pair();
            r = 0;
        }}
        """,
    )
    assert module.functions[1].uses[0].var_type is None
    assert any("Cannot infer type of local variable 'local'" in error.message for error in diagnostics)
