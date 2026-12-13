# Проект Funny (HW1–HW6)

Проект разбирает исходный код Funny, проверяет имена и типы, строит трёхадресное представление, оптимизирует его и генерирует байт-код JVM.

## Структура проекта

```text
lexer-project/
├── main.py              # Точка входа компилятора
├── funny/
│   ├── cli.py           # Командная строка
│   ├── lexer/           # Спецификация токенов, автоматы и лексер
│   ├── frontend/        # Парсер, AST и семантическая проверка
│   ├── ir/              # IR, CFG, оптимизации и исполнитель
│   └── jvm/             # Эмиттер .class и Java-рантайм
├── tests/               # Тесты компилятора
├── examples/            # Программы Funny и пример вывода IR
├── docs/                # Грамматика Funny
├── reports/             # Отчёты HW1–HW6
├── verification/hw5/    # Модель Promela и скрипт проверки Spin
├── verification/hw6/    # Фрагменты Funny и проверка примеров
└── artifacts/           # Таблица переходов ДКА
```

## Отчёты

[Отчёты HW1–HW6](reports) · [Отчёт по JVM, T1 и финалу](reports/JVM_PROJECT_REPORT.md)

## Требования

- Python 3.10+
- pytest
- JDK с поддержкой `javac --release 8` для сборки JVM и интеграционных тестов

## Установка

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

## Использование

### Запуск парсера

```bash
#Парсинг файла с выводом AST в текстовом формате
python3 main.py examples/gcd.funny
#Парсинг файла с выводом AST в JSON формате
python3 main.py examples/factorial.funny --json
#Чтение из stdin
echo "function test() returns x: int { x = 1; }" | python3 main.py --stdin
#Только этапы HW1/HW2 без семантической проверки
python3 main.py examples/factorial.funny --parse-only
```

Без `--parse-only` после разбора выполняется семантическая проверка; типизированное
AST выводится в том же текстовом или JSON формате. При семантических ошибках все
найденные сообщения с позициями печатаются в stderr, частично аннотированное AST
остается в stdout, а процесс завершается с кодом 1.

### Сборка и запуск на JVM

```bash
python3 main.py examples/factorial.funny --jvm --out-dir build/jvm
javap -s -classpath build/jvm Factorial
python3 main.py examples/divmod.funny --run testDivmod --arg=17 --arg=5
python3 main.py examples/jvm_arrays.funny --run summarize --arg '[3,5]'
```

`--jvm` записывает класс модуля и рантайм в каталог вывода. `--run`
дополнительно вызывает указанную функцию через JVM и печатает результат.
Каждый параметр передаётся своим `--arg`. Для массива используется запись
`'[1,2,3]'`. По умолчанию JVM получает оптимизированный IR. Для сравнения
доступен `--no-opt`, а для подключения курсового рантайма — `--runtime-jar`.
[Формат ABI, исключения и команды для сдачи](reports/JVM_PROJECT_REPORT.md)

### Экспорт таблицы ДКА

```bash
python3 -m funny.lexer --output artifacts/dfa_table.json
```

### Запуск тестов

```bash
python3 -m pytest -q
python3 -m pytest -v tests/test_semantic.py

#или это из корня:
venv/bin/python -m pytest -q 
venv/bin/python -m pytest -v tests/test_semantic.py
```

## Грамматика

Обзор грамматики Funny из `funny.ru.md` курса. Полная грамматика и правила выбора продукции приведены в [GRAMMAR.txt](docs/GRAMMAR.txt).

### Модуль
```
module = {function | formula}
```

### Функции
```
function = ["function"] IDENT "(" [varDef {"," varDef}] ")"
           ["requires" predicate]
           "returns" varDef {"," varDef}
           ["ensures" predicate]
           ["uses" localVarDef {"," localVarDef}]
           statement

varDef = IDENT ":" type
localVarDef = IDENT [":" type]
type = "int" | "int[]"
```

### Формулы
```
formula = IDENT "(" [varDef {"," varDef}] ")" "=>" predicate
```

### Операторы
```
statement = assignment
          | "if" "(" condition ")" statement ["else" statement]
          | "while" "(" condition ")" ["invariant" predicate] statement
          | "{" {statement} "}"
          | "assert" predicate ";"
          | "assume" predicate ";"

assignment = IDENT "=" expr ";"
           | IDENT "[" expr "]" "=" expr ";"
           | IDENT "," IDENT {"," IDENT} "=" functionCall ";"
```

### Выражения
```
expr = additive

additive = multiplicative {("+" | "-") multiplicative}
multiplicative = unary {("*" | "/") unary}
unary = "-" unary | primary
primary = INT | "true" | "false" | IDENT
        | functionCall | arrayAccess | "(" expr ")"

functionCall = (IDENT | "length") "(" [expr {"," expr}] ")"
arrayAccess = IDENT "[" expr "]"
```

### Условия
```
condition = implication

implication = or ["->" implication]
or = and {"or" and}
and = not {"and" not}
not = {"not"} condPrimary

condPrimary = "true" | "false" | comparison | "(" condition ")"
comparison = expr ("==" | "!=" | "<" | ">" | "<=" | ">=") expr
```

### Предикаты
```
predicate = predImplication

predImplication = predOr ["->" predImplication]
predOr = predAnd {"or" predAnd}
predAnd = predNot {"and" predNot}
predNot = {"not"} predPrimary

predPrimary = "true" | "false" | comparison
            | quantifier | formulaRef | "(" predicate ")"

quantifier = ("forall" | "exists") "(" varDef "|" predicate ")"
formulaRef = IDENT "(" [expr {"," expr}] ")"
```

## Приоритеты операторов

### В арифметических выражениях:
1. Унарный минус `-` 
2. Умножение и деление `*`, `/`
3. Сложение и вычитание `+`, `-`

### В условиях и предикатах:
1. Отрицание `not` 
2. Конъюнкция `and`
3. Дизъюнкция `or`
4. Импликация `->` 

## AST структура

AST представлен классами из `funny/frontend/ast_nodes.py`:

- **Module**: корень дерева, содержит списки функций и формул
- **FunctionDef**: определение функции
- **FormulaDef**: определение формулы
- **Statement**: базовый класс для операторов (Assignment, IfStatement, WhileStatement, BlockStatement, Assert, Assume)
- **Expr**: базовый класс для выражений (IntLiteral, VarRef, BinaryOp, FunctionCall, ArrayAccess)
- **Condition**: условные выражения
- **Predicate**: предикаты с кванторами

## Обработка ошибок

Парсер восстанавливается после синтаксических ошибок на границах операторов и
определений, затем выводит все найденные сообщения с позициями (строка:столбец).
При ошибке разбор завершается с кодом 1. Примеры:

```
Parse error: Expected SEMICOLON but got IDENT ('x') at 6:5
Parse error: Unclosed block (expected '}'), opened at 7:5 at 9:1
Parse error: Expected RETURNS but got LBRACE ('{') at 3:1
```

Позиции токенов берутся из лексера (HW01), который отслеживает строки и столбцы.

## Семантический анализ и типы (HW3)

`funny/frontend/semantic.py` анализирует разобранный AST и дописывает `inferred_type` каждому
выражению, чей тип удалось определить. В JSON тип представлен объектом с
`_type` (например, `{"_type": "IntType"}`). Тип вызова функции с несколькими
результатами представлен как `TupleType` с `elements`. Текстовый AST также показывает типы
после соответствующих выражений.

Поддерживаются:

- В объявлениях используются `int` и `int[]`. Логический тип `bool`
  используется для булевых литералов и результатов сравнений.
- Арифметика `+ - * /` и унарный `-` только над `int`; индексирование `int[]`
  целым индексом; `length(int[]) -> int`.
- Сравнения порядка только для `int`; `==`/`!=` для одинаковых скалярных
  типов (`int` или `bool`); логические связки и условия с булевым результатом.
- Сигнатуры функций и формул, вызовы с проверкой числа и типов аргументов,
  множественные результаты в tuple assignment, формулы и кванторы.
- Функции и формулы доступны до объявления: сигнатуры всего модуля собираются
  до проверки тел. Имена переменных функции (параметры, результаты и `uses`)
  принадлежат одной области в теле функции; параметры только для чтения, в том
  числе параметры-массивы и цели кортежного присваивания. `requires` видит
  только параметры, `ensures` — параметры и результаты, а тело и инварианты
  цикла — параметры, результаты и `uses`. Квантор создаёт вложенную область.
- Локальные переменные в `uses` могут иметь аннотацию `int` или `int[]`. Если
  аннотации нет, тип выводится по первому корректному присваиванию в теле
  функции, включая множественное присваивание из вызова функции. Противоречащие
  последующие присваивания и невозможность вывести тип диагностируются.

Проверка собирает несколько ошибок за проход и указывает строку/столбец узла.

## Промежуточное представление и оптимизации (HW4)

```bash
python3 main.py examples/hw4_optimization.funny --ir
python3 main.py examples/hw4_optimization.funny --ir --json
python3 main.py examples/hw4_optimization.funny --ir --no-opt
python3 main.py examples/hw4_optimization.funny --ir --no-simplify --no-dce
```

`--ir` выводит исходный и оптимизированный IR по каждой функции, рёбра CFG,
множества живости, граф конфликтов временных, цвета и метрики. `--json`
выбирает структурированный вывод. Ключи `--no-const-prop`, `--no-simplify`
и `--no-dce` отключают отдельные проходы. `--no-opt` отключает все проходы.
При ошибке разбора или типов CLI возвращает код 1 и выводит диагностику
с позициями в stderr.

Операнды IR — типизированные слоты `@имя`, временные `%tN` и скалярные
константы. Каждый блок `bN` заканчивается явной инструкцией `jump`,
`branch` или `return`. `branch` хранит адреса истинной и ложной ветвей
в этом порядке. Сигнатуры сохраняют исходный порядок параметров и результатов.

`funny.ir.core.lower(checked_ast)` возвращает `ModuleIR`. Для кодогенерации можно
обходить `FunctionIR.blocks` и использовать поля инструкций `op`, `defs`,
`args` и `callee`. `funny.ir.optimize.optimize(module, options)` возвращает новый IR.
Таблица инструкций, правила исполнения и метрики приведены в [отчёте HW4](reports/HW4_REPORT.md).
Вход и полный вывод доступны в [hw4_optimization.funny](examples/hw4_optimization.funny)
и [hw4_optimization.ir.txt](examples/hw4_optimization.ir.txt).

## Темпоральные спецификации и проверка модели (HW5)

Модель протокола «запрос — ответ» с пятью LTL-свойствами проверяется
в Spin. Установите Spin и компилятор C и запустите из корня проекта:

```bash
sh verification/hw5/check.sh
```

Скрипт проверяет исходную и исправленную модель и воспроизводит
контрпример для бесконечного ожидания ответа.
[Модель Promela](verification/hw5/request_response.pml) · [Отчёт HW5](reports/HW5_REPORT.md)

## Логика Хоара и слабые предусловия (HW6)

Для четырёх фрагментов Funny вручную вычислены слабые предусловия.
Для циклов доказаны сохранение инварианта и завершение. Проверку примеров
до и после оптимизации IR можно запустить из корня проекта.

```bash
python3 -m verification.hw6.check
```

[Фрагменты Funny](verification/hw6/fragments.funny) · [Отчёт HW6](reports/HW6_REPORT.md)

## Примеры

### Пример 1: Простая функция
```funny
function add(x: int, y: int)
returns sum: int
{
    sum = x + y;
}
```

### Пример 2: Функция с предусловием и циклом
```funny
function factorial(n: int)
requires n >= 0
returns result: int
ensures result >= 1
uses i: int
{
    result = 1;
    i = 1;
    while (i <= n)
    invariant result >= 1 and i >= 1
    {
        result = result * i;
        i = i + 1;
    }
}
```

### Пример 3: Формула и квантор
```funny
sorted(arr: int[], len: int) =>
    forall(i: int | i >= 0 and i < len - 1 -> arr[i] <= arr[i + 1])

function binarySearch(arr: int[], target: int, n: int)
requires sorted(arr, n)
returns index: int
{
    // ... реализация
}
```

## Проверки по этапам

| Этап | Проверки |
| --- | --- |
| HW1 | Токены, максимальная длина лексемы, позиции и лексическая диагностика |
| HW2 | Структура AST, приоритеты, ассоциативность и восстановление после синтаксических ошибок |
| HW3 | Сигнатуры, область видимости, вывод типов локальных и семантическая диагностика |
| HW4 | Результаты выполнения до и после оптимизаций, CFG, живость, раскраска и JSON-вывод |
| HW5 | Пять LTL-свойств в двух вариантах модели, воспроизведение контрпримера Spin |
| HW6 | Ручные выводы wp, инварианты и варианты циклов, сверка результатов IR |
| T1 / финал | Генерация JVM-класса, дескрипторы методов, запуск и проверка исключений |
