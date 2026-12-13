"""Translate typed Funny IR into JVM instructions."""

from struct import pack

from funny.ir.core import Constant, FunctionIR, Instruction, Location, ModuleIR, Operand, Terminator
from funny.jvm.classfile import ClassFile, ConstantPool, u2


ARRAY = "ImmutableIntArray"
TUPLE = "FunnyTuple"
DESCRIPTORS = {"int": "I", "bool": "Z", "int[]": f"L{ARRAY};"}
ARITHMETIC = {"+": 0x60, "-": 0x64, "*": 0x68, "/": 0x6C, "neg": 0x74}
COMPARISONS = {"==": 0x9F, "!=": 0xA0, "<": 0xA1, ">=": 0xA2, ">": 0xA3, "<=": 0xA4}
ARRAY_OPERATIONS = {
    "length": ("length", "()I"),
    "get": ("get", "(I)I"),
    "set": ("with", f"(II)L{ARRAY};"),
}


def return_type(function: FunctionIR) -> str:
    if len(function.results) == 1:
        return DESCRIPTORS[function.results[0].type]
    if all(result.type == "int" for result in function.results):
        return "[I"
    return f"L{TUPLE};"


def descriptor(function: FunctionIR) -> str:
    params = "".join(DESCRIPTORS[param.type] for param in function.params)
    return f"({params}){return_type(function)}"


class Bytecode:
    def __init__(self, pool: ConstantPool) -> None:
        self.pool = pool
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.jumps: list[tuple[int, str]] = []

    def emit(self, *values: int) -> None:
        self.code.extend(values)

    def reference(self, opcode: int, index: int) -> None:
        self.emit(opcode)
        self.code.extend(u2(index))

    def integer(self, value: int) -> None:
        if -1 <= value <= 5:
            self.emit(0x03 + value)  # iconst_m1 through iconst_5
        elif -128 <= value <= 127:
            self.emit(0x10, value & 0xFF)  # bipush
        elif -32768 <= value <= 32767:
            self.emit(0x11)  # sipush
            self.code.extend(pack(">h", value))
        else:
            self.reference(0x13, self.pool.integer(value))  # ldc_w

    def local(self, opcode: int, index: int) -> None:
        if index <= 255:
            self.emit(opcode, index)
        else:
            self.emit(0xC4)  # wide
            self.reference(opcode, index)

    def invoke(self, opcode: int, owner: str, name: str, signature: str) -> None:
        self.reference(opcode, self.pool.method_ref(owner, name, signature))

    def jump(self, label: str) -> None:
        self.jumps.append((len(self.code), label))
        self.emit(0xC8, 0, 0, 0, 0)  # goto_w

    def finish(self) -> bytes:
        for index, label in self.jumps:
            self.code[index + 1:index + 5] = pack(">i", self.labels[label] - index)
        return bytes(self.code)


class MethodEmitter:
    def __init__(self, cls: ClassFile, owner: str, function: FunctionIR, functions: dict[str, FunctionIR]):
        self.cls = cls
        self.owner = owner
        self.function = function
        self.functions = functions
        self.code = Bytecode(cls.pool)
        slots = [*function.params, *function.results, *function.locals]
        slots.extend(target for block in function.blocks for instr in block.instructions for target in instr.defs)
        self.slots = {slot: index for index, slot in enumerate(dict.fromkeys(slots))}
        self.max_stack = 4  # array packing and unpacking need at most four stack entries
        if len(function.params) > 255 or len(self.slots) > 65535:
            raise ValueError(f"JVM slot limit exceeded in '{function.name}'")

    def load(self, operand: Operand) -> None:
        if isinstance(operand, Constant):
            self.code.integer(operand.value)
        else:
            opcode = 0x19 if operand.type == "int[]" else 0x15  # aload / iload
            self.code.local(opcode, self.slots[operand])

    def store(self, target: Location) -> None:
        opcode = 0x3A if target.type == "int[]" else 0x36  # astore / istore
        self.code.local(opcode, self.slots[target])

    def emit_function(self) -> None:
        for slot in (*self.function.results, *self.function.locals):
            self.code.integer(0)
            if slot.type == "int[]":
                self.code.emit(0xBC, 10)  # newarray int
                self.code.invoke(0xB8, ARRAY, "of", f"([I)L{ARRAY};")
            self.store(slot)

        for block in self.function.blocks:
            self.code.labels[block.label] = len(self.code.code)
            for instruction in block.instructions:
                self.instruction(instruction)
            self.terminator(block.terminator)

        self.cls.add_method(
            self.function.name, descriptor(self.function), self.code.finish(), self.max_stack, len(self.slots)
        )

    def instruction(self, instr: Instruction) -> None:
        if instr.predicate is not None:
            return
        for operand in instr.args:
            self.load(operand)
        if instr.op == "call":
            self.call(instr)
            return
        if instr.op in ARITHMETIC:
            self.code.emit(ARITHMETIC[instr.op])
        elif instr.op in COMPARISONS:
            # if_icmp* true; iconst_0; goto join; true: iconst_1; join:
            self.code.emit(COMPARISONS[instr.op], 0, 7, 0x03, 0xA7, 0, 4, 0x04)
        elif instr.op in ARRAY_OPERATIONS:
            name, signature = ARRAY_OPERATIONS[instr.op]
            self.code.invoke(0xB6, ARRAY, name, signature)
        elif instr.op != "mov":
            raise ValueError(f"Unsupported JVM operation '{instr.op}'")
        self.store(instr.defs[0])

    def call(self, instr: Instruction) -> None:
        callee = self.functions[instr.callee]
        self.max_stack = max(self.max_stack, len(instr.args))
        self.code.invoke(0xB8, self.owner, callee.name, descriptor(callee))
        if len(instr.defs) == 1:
            self.store(instr.defs[0])
            return
        packed_ints = return_type(callee) == "[I"
        for index, target in enumerate(instr.defs):
            self.code.emit(0x59)  # dup the tuple handle
            self.code.integer(index)
            if packed_ints:
                self.code.emit(0x2E)  # iaload
            else:
                getter = "getArray" if target.type == "int[]" else "getInt"
                self.code.invoke(0xB6, TUPLE, getter, f"(I){DESCRIPTORS[target.type]}")
            self.store(target)
        self.code.emit(0x57)  # pop the tuple handle

    def terminator(self, term: Terminator) -> None:
        if term.op == "jump":
            self.code.jump(term.targets[0])
        elif term.op == "branch":
            self.load(term.args[0])
            self.code.emit(0x99, 0, 8)  # ifeq skips the first goto_w
            self.code.jump(term.targets[0])
            self.code.jump(term.targets[1])
        elif term.op == "return":
            self.return_values(term.args)
        else:
            raise ValueError(f"Unsupported JVM terminator '{term.op}'")

    def return_values(self, operands: tuple[Operand, ...]) -> None:
        result = return_type(self.function)
        if len(operands) == 1:
            self.load(operands[0])
            self.code.emit(0xB0 if result.startswith("L") else 0xAC)  # areturn / ireturn
            return
        self.code.integer(len(operands))
        packed_ints = result == "[I"
        if packed_ints:
            self.code.emit(0xBC, 10)  # newarray int
        else:
            self.code.reference(0xBD, self.cls.pool.class_ref("java/lang/Object"))  # anewarray
        for index, (operand, slot) in enumerate(zip(operands, self.function.results, strict=True)):
            self.code.emit(0x59)  # dup the array handle
            self.code.integer(index)
            self.load(operand)
            if not packed_ints and slot.type == "int":
                self.code.invoke(0xB8, "java/lang/Integer", "valueOf", "(I)Ljava/lang/Integer;")
            self.code.emit(0x4F if packed_ints else 0x53)  # iastore / aastore
        if not packed_ints:
            self.code.invoke(0xB8, TUPLE, "of", f"([Ljava/lang/Object;)L{TUPLE};")
        self.code.emit(0xB0)


def emit_class(module: ModuleIR, class_name: str) -> bytes:
    cls = ClassFile(class_name)
    functions = {function.name: function for function in module.functions}
    for function in module.functions:
        MethodEmitter(cls, class_name, function, functions).emit_function()
    return cls.encode()
