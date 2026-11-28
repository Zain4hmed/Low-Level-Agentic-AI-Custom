def write_text_to_file(dir_path: str, filename: str, content: str):
    from pathlib import Path
    Path(dir_path) / filename
    (Path(dir_path) / filename).write_text(content, encoding='utf-8')
    return {'status':'success','file_path':str(Path(dir_path) / filename)}
