from typing import BinaryIO

class SvgPathImage:
    def save(self, stream: BinaryIO, kind: str | None = None) -> None: ...
