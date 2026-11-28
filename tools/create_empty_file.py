
from pathlib import Path

def create_empty_file(dir_path, filename):
    Path(dir_path).mkdir(parents=True, exist_ok=True)
    Path(dir_path, filename).touch(exist_ok=True)
    return {"status": "success", "file_path": str(Path(dir_path) / filename)}
