"""Small JVM class-file writer for public static methods."""

from struct import pack


def u2(value: int) -> bytes:
    return pack(">H", value)


def u4(value: int) -> bytes:
    return pack(">I", value)


class ConstantPool:
    def __init__(self) -> None:
        self.entries: dict[bytes, int] = {}

    def add(self, entry: bytes) -> int:
        index = len(self.entries) + 1
        if entry not in self.entries and index >= 65535:
            raise ValueError("JVM constant pool limit exceeded")
        return self.entries.setdefault(entry, index)

    def utf8(self, value: str) -> int:
        # All generated names and descriptors are ASCII.
        data = value.encode("ascii")
        if len(data) > 65535:
            raise ValueError("JVM constant name is too long")
        return self.add(b"\x01" + u2(len(data)) + data)

    def integer(self, value: int) -> int:
        return self.add(b"\x03" + pack(">i", value))

    def class_ref(self, name: str) -> int:
        return self.add(b"\x07" + u2(self.utf8(name)))

    def method_ref(self, owner: str, name: str, descriptor: str) -> int:
        cls = self.class_ref(owner)
        signature = self.add(b"\x0c" + u2(self.utf8(name)) + u2(self.utf8(descriptor)))
        return self.add(b"\x0a" + u2(cls) + u2(signature))

    def encode(self) -> bytes:
        return u2(len(self.entries) + 1) + b"".join(self.entries)


class ClassFile:
    def __init__(self, name: str) -> None:
        self.pool = ConstantPool()
        self.this_class = self.pool.class_ref(name)
        self.super_class = self.pool.class_ref("java/lang/Object")
        self.methods: list[bytes] = []

    def add_method(self, name: str, descriptor: str, code: bytes, stack: int, locals_count: int) -> None:
        if len(code) > 65535 or locals_count > 65535:
            raise ValueError(f"JVM method size limit exceeded in '{name}'")
        # Code attribute, with no exception table or nested attributes.
        body = u2(stack) + u2(locals_count) + u4(len(code)) + code + b"\0\0\0\0"
        attribute = u2(self.pool.utf8("Code")) + u4(len(body)) + body
        public_static = u2(0x0009)
        self.methods.append(
            public_static + u2(self.pool.utf8(name)) + u2(self.pool.utf8(descriptor)) + u2(1) + attribute
        )

    def encode(self) -> bytes:
        if len(self.methods) > 65535:
            raise ValueError("JVM method count limit exceeded")
        header = b"\xca\xfe\xba\xbe" + u2(0) + u2(49)
        public_final_super = u2(0x0031)
        return (
            header + self.pool.encode() + public_final_super
            + u2(self.this_class) + u2(self.super_class)
            + u2(0) + u2(0)  # interfaces and fields
            + u2(len(self.methods)) + b"".join(self.methods)
            + u2(0)  # class attributes
        )
