import pathlib

def read_text_from_file(file_path: str) -> str:
    """Read and return the entire content of the file at file_path."""
    p = pathlib.Path(file_path)
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8")
