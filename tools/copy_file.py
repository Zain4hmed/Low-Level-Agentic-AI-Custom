import shutil

def copy_file(source_path: str, dest_path: str) -> str:
    """Copy file from source_path to dest_path."""
    shutil.copy2(source_path, dest_path)
    return f"Copied {source_path} to {dest_path}"
