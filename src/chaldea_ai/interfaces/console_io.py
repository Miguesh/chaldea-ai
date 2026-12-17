from pathlib import Path

from pydantic import TypeAdapter


def write_output(content: bytes, output: Path | None) -> None:
    if output is None:
        print(content.decode(), end="")
        return
    file = output.open("xb")
    try:
        with file:
            file.write(content)
    except OSError:
        output.unlink(missing_ok=True)
        raise


def emit(value: object) -> None:
    print(TypeAdapter(type(value)).dump_json(value, indent=2, ensure_ascii=True).decode())
