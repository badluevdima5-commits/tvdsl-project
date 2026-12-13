"""Write a JVM module and invoke its exported methods."""

import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from funny.ir.core import ModuleIR
from funny.jvm.emit import emit_class


RUNTIME = Path(__file__).with_name("runtime")
RUNTIME_CLASSES = {"ImmutableIntArray", "FunnyLauncher", "FunnyTuple"}


def default_class_name(source: Path | None) -> str:
    pieces = re.findall(r"[A-Za-z0-9]+", source.stem) if source else []
    name = "".join(piece[0].upper() + piece[1:] for piece in pieces) or "FunnyModule"
    return f"Funny{name}" if name[0].isdigit() or name in RUNTIME_CLASSES else name


def validate_class_name(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name) or name in RUNTIME_CLASSES:
        raise ValueError(f"Invalid or reserved JVM class name '{name}'")


def compile_jvm(module: ModuleIR, name: str, output: Path, runtime_jar: Path | None = None) -> Path:
    validate_class_name(name)
    bytecode = emit_class(module, name)
    sources = [RUNTIME / "FunnyLauncher.java", RUNTIME / "FunnyTuple.java"]
    options = ["--release", "8", "-Xlint:-options"]
    if runtime_jar is None:
        sources.append(RUNTIME / "ImmutableIntArray.java")
    else:
        if not runtime_jar.is_file():
            raise ValueError(f"Runtime JAR not found at '{runtime_jar}'")
        options.extend(["-classpath", str(runtime_jar.resolve())])

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        staging = Path(directory)
        subprocess.run(["javac", *options, "-d", str(staging), *map(str, sources)], check=True)
        (staging / f"{name}.class").write_bytes(bytecode)
        for path in staging.iterdir():
            path.replace(output / path.name)
    return output / f"{name}.class"


def run_jvm(class_file: Path, function: str, arguments: list[str], runtime_jar: Path | None = None) -> int:
    classpath = [str(class_file.parent.resolve())]
    if runtime_jar is not None:
        classpath.insert(0, str(runtime_jar.resolve()))
    command = [
        "java", "-Xverify:all", "-cp", os.pathsep.join(classpath), "FunnyLauncher",
        class_file.stem, function, *arguments,
    ]
    return subprocess.run(command, check=False).returncode
