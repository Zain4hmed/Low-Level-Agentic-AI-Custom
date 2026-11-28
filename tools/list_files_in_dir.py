def list_files_in_dir(dir_path: str):
    if not Path(dir_path).is_dir():
        return []
    return [{"name": dir_path.name, "extension": dir_path.suffix} for dir_path in Path(dir_path).iterdir() if dir_path.is_file()]
