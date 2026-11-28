import shutil

def copy_file_with_new_name(source_path: str, dest_path: str) -> str:
    """Copy file from source_path to dest_path, preserving metadata."""
    shutil.copy2(source_path, dest_path)
    return f"Copied {source_path} to {dest_path}"
