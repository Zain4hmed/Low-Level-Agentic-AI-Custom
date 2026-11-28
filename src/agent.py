from __future__ import annotations

import ast
import builtins
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "tools"
MANIFEST = TOOLS_DIR / "manifest.json"
API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
MAX_TOOL_ROUNDS = 8
ACTIVE_REQUESTED_PATHS: tuple[Path, ...] = ()
API_CALL_COUNT = 0

# Generated tools run with restricted builtins and import rules.
SAFE_BUILTINS = {
    "len": len, "str": str, "int": int, "float": float, "bool": bool,
    "list": list, "dict": dict, "tuple": tuple, "set": set,
    "sorted": sorted, "enumerate": enumerate, "range": range,
    "min": min, "max": max, "sum": sum, "any": any, "all": all,
    "zip": zip, "isinstance": isinstance, "Exception": Exception,
    "ValueError": ValueError, "TypeError": TypeError,
    "FileNotFoundError": FileNotFoundError, "PermissionError": PermissionError,
    "KeyError": KeyError, "RuntimeError": RuntimeError, "OSError": OSError,
    "open": open, "input": input, "print": print,
}
SAFE_PATH_METHODS = {
    "iterdir", "is_file", "is_dir", "exists", "suffix", "name", "stem",
    "suffixes", "parts", "parent", "stat", "resolve", "with_suffix",
    "glob", "rglob", "as_posix", "absolute", "open", "read_text",
    "read_bytes", "write_text", "write_bytes", "mkdir", "unlink", "rename",
    "replace", "rmdir", "touch", "is_absolute", "with_name", "joinpath",
}
BLOCKED_IMPORTS = {
    "os", "subprocess", "sys", "builtins", "importlib", "ctypes",
    "multiprocessing", "socket", "_thread", "threading", "signal", "pty",
    "winreg", "_winapi", "code", "codeop", "runpy", "pickle", "marshal",
}


def copy_file(source: str | Path, destination: str | Path) -> str:
    """Copy one explicitly requested file without overwriting existing files."""
    src = Path(source).resolve(strict=True)
    dst = Path(destination).resolve()
    if not src.is_file():
        raise ValueError(f"Source is not a file: {src.name}")
    if not any(src == root or root in src.parents for root in ACTIVE_REQUESTED_PATHS):
        raise ValueError("Source must stay within a path explicitly supplied in the task.")
    if dst.is_dir():
        target = dst / src.name
    elif dst.exists():
        raise FileExistsError(f"Destination already exists: {dst.name}")
    elif dst.suffix:
        target = dst
    else:
        raise FileNotFoundError("Destination folder does not exist. Create it first, then retry.")
    if not any(target == root or root in target.parents for root in ACTIVE_REQUESTED_PATHS):
        raise ValueError("Destination must stay within a path explicitly supplied in the task.")
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite existing file: {target.name}")
    if not target.parent.is_dir():
        raise FileNotFoundError("Destination folder does not exist. Create it first, then retry.")
    shutil.copy2(src, target)
    return f"Copied {src.name} to {target}"


def schedule_pc_shutdown(delay_seconds: int = 60) -> str:
    """Schedule Windows shutdown with a cancellable countdown."""
    if os.name != "nt":
        raise OSError("PC shutdown helper is available only on Windows.")
    if not isinstance(delay_seconds, int) or not 60 <= delay_seconds <= 3600:
        raise ValueError("Shutdown delay must be between 60 and 3600 seconds.")
    subprocess.run(["shutdown.exe", "/s", "/t", str(delay_seconds)], check=True, capture_output=True, text=True)
    return f"Shutdown scheduled in {delay_seconds} seconds. Cancel it with: shutdown.exe /a"


def cancel_pc_shutdown() -> str:
    """Cancel a pending Windows shutdown countdown."""
    if os.name != "nt":
        raise OSError("PC shutdown helper is available only on Windows.")
    subprocess.run(["shutdown.exe", "/a"], check=True, capture_output=True, text=True)
    return "Pending shutdown canceled."


def restricted_import(name: str, globals: Any = None, locals: Any = None,
                      fromlist: tuple[str, ...] = (), level: int = 0) -> Any:
    if level != 0 or name.startswith("_") or name.split(".")[0] in BLOCKED_IMPORTS:
        raise ImportError(f"Generated tools cannot import {name!r}.")
    return builtins.__import__(name, globals, locals, fromlist, level)


TOOL_BUILTINS = {**SAFE_BUILTINS, "__import__": restricted_import}


SAFE_AST_NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AugAssign,
    ast.AnnAssign, ast.Expr, ast.If, ast.For, ast.Break, ast.Continue,
    ast.Pass, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.Constant, ast.Name,
    ast.Load, ast.Store, ast.Call, ast.Attribute, ast.Subscript, ast.Slice,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.ListComp,
    ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.comprehension, ast.keyword, ast.JoinedStr, ast.FormattedValue,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, ast.Eq, ast.NotEq, ast.Lt,
    ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
    ast.Import, ast.ImportFrom, ast.alias, ast.Try, ast.ExceptHandler,
    ast.Raise, ast.With, ast.withitem,
)


def groq_request(messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, force: str | bool = False) -> dict[str, Any]:
    global API_CALL_COUNT
    API_CALL_COUNT += 1
    print(f"[Groq API request #{API_CALL_COUNT} | {MODEL}]", file=sys.stderr)
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise RuntimeError("Set GROQ_API_KEY to your Groq API key before running the agent.")
    payload: dict[str, Any] = {"model": MODEL, "messages": messages, "tools": tools, "tool_choice": ({"type": "function", "function": {"name": force}} if isinstance(force, str) else ("required" if force else "auto")), "temperature": 0.2}
    response = requests.post(API_URL, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=90)
    if not response.ok:
        retry_after = response.headers.get("retry-after")
        wait_note = f" Retry-After: {retry_after}s." if retry_after else ""
        raise RuntimeError(f"Groq API request #{API_CALL_COUNT} returned HTTP {response.status_code}.{wait_note} {response.text[:1200]}")
    return response.json()["choices"][0]["message"]


def valid_schema(schema: Any) -> bool:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False
    schema["additionalProperties"] = False
    props = schema.get("properties")
    required = schema.get("required")
    if not isinstance(props, dict):
        return False
    if required is None:
        required = list(props)
    if not isinstance(required, list) or not set(required).issubset(props):
        return False
    for name, spec in props.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name) or not isinstance(spec, dict):
            return False
        kind = spec.get("type")
        if kind not in {"string", "integer", "number", "boolean", "array", "object"}:
            return False
        if spec.get("type") == "string" and not isinstance(spec.get("description", ""), str):
            return False
        if kind == "array" and (not isinstance(spec.get("items"), dict) or spec["items"].get("type") not in {"string", "integer", "number", "boolean"}):
            return False
        if kind == "object" and (not isinstance(spec.get("properties"), dict) or spec.get("additionalProperties") is not False):
            return False
    # Keep the generated function signature simple and unambiguous.
    schema["required"] = list(props)
    return True


class ToolGuard(ast.NodeVisitor):
    def __init__(self, allowed_names: set[str]):
        self.allowed_names = allowed_names

    def generic_visit(self, node: ast.AST) -> None:
        if not isinstance(node, SAFE_AST_NODES):
            raise ValueError(f"Generated code uses a disallowed Python construct: {type(node).__name__}")
        super().generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            raise ValueError(f"Generated code uses a disallowed attribute: {node.attr}")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load) and node.id not in self.allowed_names:
            raise ValueError(f"Generated code uses an unknown name: {node.id}")


def validate_source(source: str, name: str, schema: dict[str, Any]) -> ast.Module:
    if not isinstance(source, str) or len(source) > 12000:
        raise ValueError("Tool source must be text under 12,000 characters.")
    tree = ast.parse(source, mode="exec")
    # A module docstring is harmless; discard it before checking/executing code.
    body = [node for node in tree.body if not (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )]
    functions = [node for node in body if isinstance(node, ast.FunctionDef)]
    imports = [node for node in body if isinstance(node, (ast.Import, ast.ImportFrom))]
    if len(functions) != 1 or len(body) != len(functions) + len(imports):
        raise ValueError("Return approved imports followed by exactly one function. Do not include examples, markdown fences, or other top-level code.")
    for node in imports:
        modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
        if any(module.startswith("_") or module.split(".")[0] in BLOCKED_IMPORTS for module in modules) or any(alias.name == "*" for alias in node.names):
            raise ValueError(f"These imports are blocked: {', '.join(sorted(BLOCKED_IMPORTS))}.")
    tree.body = body
    fn = functions[0]
    expected = list(schema["properties"])
    actual = [arg.arg for arg in fn.args.args]
    if len(actual) != len(expected):
        raise ValueError(f"Parameter count mismatch for {name}: schema has {expected}; function declares {actual}.")
    # Normalize common model naming drift. Tool calls use keyword arguments,
    # so matching parameters by schema order is safe when the names differ.
    if set(actual) != set(expected):
        rename_map = dict(zip(actual, expected))
        for arg, expected_name in zip(fn.args.args, expected):
            arg.arg = expected_name
        class RenameParameters(ast.NodeTransformer):
            def visit_Name(self, node: ast.Name) -> ast.AST:
                if node.id in rename_map:
                    node.id = rename_map[node.id]
                return node
        RenameParameters().visit(fn)
    # Parameter order itself does not matter because calls use keyword arguments.
    fn.name = name
    if fn.args.defaults or fn.args.kwonlyargs or fn.args.vararg or fn.args.kwarg or fn.decorator_list:
        raise ValueError(f"{name} must use required positional-or-keyword parameters only, with no defaults, *args, **kwargs, or decorators.")
    imported_names = {
        alias.asname or alias.name.split(".")[0]
        for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names if alias.name != "*"
    }
    local_names = {
        node.id for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    } | {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)} | {
        node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)
    } | {
        node.name for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and node.name
    }
    allowed = set(SAFE_BUILTINS) | {"Path", "copy_file", "schedule_pc_shutdown", "cancel_pc_shutdown", fn.name} | set(actual) | imported_names | local_names
    ToolGuard(allowed).visit(tree)
    return tree


def load_tools() -> dict[str, dict[str, Any]]:
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    if not MANIFEST.exists():
        MANIFEST.write_text("{}\n", encoding="utf-8")
    try:
        raw = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Cannot read tool registry: {exc}") from exc
    loaded: dict[str, dict[str, Any]] = {}
    for name, meta in raw.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name) or not isinstance(meta, dict) or not valid_schema(meta.get("parameters")):
            print(f"Skipping invalid tool registry entry: {name}", file=sys.stderr)
            continue
        source_path = TOOLS_DIR / f"{name}.py"
        if not source_path.is_file():
            continue
        try:
            tree = validate_source(source_path.read_text(encoding="utf-8"), name, meta["parameters"])
            env: dict[str, Any] = {"__builtins__": TOOL_BUILTINS, "Path": Path, "copy_file": copy_file, "schedule_pc_shutdown": schedule_pc_shutdown, "cancel_pc_shutdown": cancel_pc_shutdown}
            exec(compile(tree, str(source_path), "exec"), env)
            loaded[name] = {**meta, "function": env[name], "path": source_path}
        except Exception as exc:
            print(f"Skipping tool {name}: {exc}", file=sys.stderr)
    return loaded


def save_tool(name: str, description: str, schema: dict[str, Any], source: str, tools: dict[str, dict[str, Any]]) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name) or name in {"create_python_tool", "schedule_pc_shutdown", "cancel_pc_shutdown"} or name in tools:
        raise ValueError("Tool name is invalid, reserved, or already exists.")
    if not isinstance(description, str) or not description.strip() or len(description) > 300:
        raise ValueError("Tool description must be 1–300 characters.")
    if not valid_schema(schema):
        raise ValueError("Tool parameters must be a strict JSON object schema with primitive fields.")
    tree = validate_source(source, name, schema)
    path = TOOLS_DIR / f"{name}.py"
    if path.exists():
        raise ValueError("Refusing to overwrite an existing tool file.")
    path.write_text(source.rstrip() + "\n", encoding="utf-8")
    registry = {key: {"description": val["description"], "parameters": val["parameters"]} for key, val in tools.items()}
    registry[name] = {"description": description.strip(), "parameters": schema}
    MANIFEST.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    env: dict[str, Any] = {"__builtins__": TOOL_BUILTINS, "Path": Path, "copy_file": copy_file, "schedule_pc_shutdown": schedule_pc_shutdown, "cancel_pc_shutdown": cancel_pc_shutdown}
    exec(compile(tree, str(path), "exec"), env)
    tools[name] = {"description": description.strip(), "parameters": schema, "function": env[name], "path": path}
    print(f"Created reusable Python tool: {path.name}")


def tool_definition(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": schema}}


def create_definition() -> dict[str, Any]:
    return tool_definition("create_python_tool", "Create and persist a Python tool for any task capability that is not already available. Tools may import installed Python modules except blocked system/execution modules. Use schedule_pc_shutdown(delay_seconds) or cancel_pc_shutdown() for Windows power actions; never invoke subprocess directly.", {
        "type": "object", "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "description": "snake_case Python tool name"},
            "description": {"type": "string", "description": "Short purpose of the tool"},
            "parameters": {"type": "object", "description": "Strict JSON Schema object with primitive fields only", "additionalProperties": False, "properties": {"type": {"type": "string"}, "additionalProperties": {"type": "boolean"}, "properties": {"type": "object"}, "required": {"type": "array"}}},
            "source": {"type": "string", "description": "Approved Python library imports followed by one function. Function arguments must match the parameters schema. Use the copy_file helper for guarded copies when suitable."}
        }, "required": ["name", "description", "parameters", "source"]
    })


def safe_user_task(task: str) -> tuple[str, dict[str, str]]:
    # Replace Windows/Unix absolute paths with aliases before any prompt is sent to Groq.
    paths: dict[str, str] = {}
    pattern = re.compile(r'''(?P<quoted>"[A-Za-z]:\\[^\"]+"|'[A-Za-z]:\\[^']+'|"/[^\"]+"|'/[^']+')|(?P<plain>(?<![A-Za-z0-9_])[A-Za-z]:\\[^\s"'<>|]+|(?<![A-Za-z0-9_:/])/(?!/)(?:[^\s"'<>|]+/?)+)''')
    def replace(match: re.Match[str]) -> str:
        raw = match.group("quoted") or match.group("plain") or match.group(0)
        if raw[:1] in {"'", '"'}:
            raw = raw[1:-1]
        raw = raw.rstrip(".,;:)")
        if raw not in paths.values():
            alias = f"PATH_{len(paths) + 1}"
            paths[alias] = raw
        return next(alias for alias, value in paths.items() if value == raw)
    return pattern.sub(replace, task), paths


def restore_arguments(value: Any, paths: dict[str, str]) -> Any:
    if isinstance(value, str) and value in paths:
        return paths[value]
    if isinstance(value, str):
        for alias, root in sorted(paths.items(), key=lambda item: len(item[0]), reverse=True):
            for separator in ("/", "\\"):
                prefix = alias + separator
                if value.startswith(prefix):
                    relative = value[len(prefix):].replace("/", os.sep).replace("\\", os.sep)
                    return str(Path(root) / relative)
    if isinstance(value, list):
        return [restore_arguments(item, paths) for item in value]
    if isinstance(value, dict):
        return {key: restore_arguments(item, paths) for key, item in value.items()}
    return value


def redact_output(value: Any, paths: dict[str, str]) -> Any:
    if isinstance(value, str):
        for alias, path in paths.items():
            value = value.replace(path, alias)
        return value
    if isinstance(value, list):
        return [redact_output(item, paths) for item in value]
    if isinstance(value, dict):
        return {key: redact_output(item, paths) for key, item in value.items()}
    return value


def run_task(task: str) -> str:
    global API_CALL_COUNT
    API_CALL_COUNT = 0
    create_tool_only = bool(re.match(r"\s*(?:(?:please|can you)\s+)*(?:create|make|build)\b.*\btool\b", task, re.IGNORECASE))
    safe_task, path_map = safe_user_task(task)
    if re.search(r"\b(same (?:location|folder)|where (?:this|the) script|current project folder)\b", task, re.IGNORECASE):
        path_map["PROJECT_DIR"] = str(ROOT)
        safe_task = re.sub(r"same (?:location|folder) as (?:this|the) script(?: file)?", "PROJECT_DIR", safe_task, flags=re.IGNORECASE)
        safe_task = re.sub(r"where (?:this|the) script(?: file)? is", "PROJECT_DIR", safe_task, flags=re.IGNORECASE)
    global ACTIVE_REQUESTED_PATHS
    ACTIVE_REQUESTED_PATHS = tuple(Path(path).resolve() for path in path_map.values())
    tools = load_tools()
    definitions = [create_definition()]
    definitions.extend(tool_definition(name, meta["description"], meta["parameters"]) for name, meta in tools.items())
    messages: list[dict[str, Any]] = [{"role": "system", "content": (
        "You are a self-extending Python assistant. You have no task capabilities until a Python tool exists. "
        "Answer general questions directly. For an actionable task, reuse an existing tool only if it fully completes the task; otherwise create one suitable tool before doing partial work. Then call the tool and report its result. "
        "Create task-specific tools using any installed Python module except os, subprocess, sys, builtins, importlib, ctypes, multiprocessing, socket, _thread, threading, signal, pty, winreg, _winapi, code, codeop, runpy, pickle, or marshal. "
        "Tools may perform the requested file, data, or network task. The copy_file helper is available for guarded copies. "
        "For Windows power actions, generated Python wrappers may call the local helpers schedule_pc_shutdown(delay_seconds) or cancel_pc_shutdown(); these helpers are not Groq tools. If a registered schedule_shutdown tool is available, call that tool for an explicit shutdown request. Shutdown scheduling requires at least 60 seconds. Never call subprocess directly. "
        "If the user asks you to create/build a tool, create and save it only; do not call the new tool in that same task. "
        "For any form-filling task, use the fill_html_form tool when available. If the user means the page already open in their debugging-enabled Chromium browser, pass form_url='CURRENT_TAB'; otherwise pass the requested URL to open a new page. It reads profile data locally, fills standard HTML controls, uploads only files mapped in the profile, and never submits. Leave passwords, CAPTCHA, agreement, consent, and confirmation fields for manual review. "
        "For a request to open a page in the user's debugging-enabled Chromium browser, use navigate_current_tab. For Naukri recommended jobs, use https://www.naukri.com/mnjuser/recommendedjobs. Opening a page is not permission to apply to jobs, submit forms, or make account changes. "
        "Never invent a root path: use only PATH_n or PROJECT_DIR aliases supplied in the task. "
        "If the task names a file inside a supplied folder, pass the source as the folder alias plus the filename (for example PATH_1/zain.txt), not as the folder alone. The agent resolves alias/relative-child locally. For file-copy tools, source_path must be a file path and dest_path may be the destination folder. "
        "Never run shell commands, call subprocess, or import unlisted modules. Follow the user's requested scope and avoid unrelated file paths. "
        "For listing files, return each filename and extension. Keep results concise."
    )}, {"role": "user", "content": safe_task}]
    force_create: str | bool = False
    for _ in range(MAX_TOOL_ROUNDS):
        message = groq_request(messages, definitions, force=force_create)
        force_create = False
        calls = message.get("tool_calls") or []
        if not calls:
            print(f"[Groq API] Task finished after {API_CALL_COUNT} request(s).", file=sys.stderr)
            return message.get("content") or "The model returned no text."
        messages.append(message)
        for call in calls:
            fn = call["function"]
            name = fn["name"]
            args = json.loads(fn.get("arguments") or "{}")
            print(f"[Agent] Model requested tool: {name}", file=sys.stderr)
            if name == "create_python_tool":
                try:
                    save_tool(args["name"], args["description"], args["parameters"], args["source"], tools)
                except (ValueError, SyntaxError, KeyError, TypeError) as exc:
                    print(f"[Agent] Tool creation rejected: {exc}", file=sys.stderr)
                    result = {"creation_error": str(exc), "instruction": "Revise the Python source and call create_python_tool again. Output approved imports followed by exactly one function, no markdown, and only permitted syntax."}
                    force_create = "create_python_tool"
                else:
                    definitions.append(tool_definition(args["name"], args["description"], args["parameters"]))
                    if create_tool_only:
                        print(f"[Groq API] Tool created after {API_CALL_COUNT} request(s); not executed.", file=sys.stderr)
                        return f"Created reusable Python tool: {args['name']}. It has not been run."
                    result = {"created": args["name"], "instruction": "Now use this tool to fulfill the user's request."}
                    force_create = args["name"]
            else:
                if name not in tools:
                    raise RuntimeError(f"Model requested an unavailable tool: {name}")
                restored = restore_arguments(args, path_map)
                print(f"[Agent] Running local tool: {name}", file=sys.stderr)
                result = tools[name]["function"](**restored)
                result = redact_output(result, path_map)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False, default=str)[:12000]})
    raise RuntimeError("Tool loop limit reached before the task completed.")


def main() -> int:
    task = " ".join(sys.argv[1:]).strip()
    if not task:
        task = input("What should the agent do? ").strip()
    if not task:
        print("No task supplied.", file=sys.stderr)
        return 2
    try:
        print(run_task(task))
        return 0
    except Exception as exc:
        print(f"Agent error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())





