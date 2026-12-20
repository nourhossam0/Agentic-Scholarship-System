"""Interactive stdio MCP client for testing the Master Admission System server.

No LLM: you pick a tool and type its arguments. It starts the server as a subprocess
(python -m mcp_server.server) and talks to it over stdin/stdout.

Usage:  python mcp_client.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parent


def _type_of(schema: dict) -> str:
    if "anyOf" in schema:
        return " | ".join(_type_of(s) for s in schema["anyOf"])
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    t = schema.get("type", "any")
    if t == "array":
        return f"list[{_type_of(schema.get('items', {}))}]"
    if "enum" in schema:
        return " | ".join(repr(e) for e in schema["enum"])
    return t


def print_tools(tools) -> None:
    for i, t in enumerate(tools, 1):
        print(f"\n[{i}] {t.name}\n    {t.description}")
        props = t.input_schema.get("properties", {})
        required = set(t.input_schema.get("required", []))
        for name, s in props.items():
            flag = "required" if name in required else f"optional, default={json.dumps(s.get('default'))}"
            desc = f" - {s['description']}" if s.get("description") else ""
            print(f"      {name}: {_type_of(s)} ({flag}){desc}")


def parse_value(raw: str, schema: dict):
    """JSON if it parses (numbers, booleans, lists, objects, null), otherwise a plain string."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def ask_arguments(tool) -> dict | None:
    props = tool.input_schema.get("properties", {})
    required = set(tool.input_schema.get("required", []))
    print("\nEnter values (JSON for numbers/lists/objects; plain text for strings). "
          "Empty = skip optional field. Type :json to paste all arguments as one JSON object, :back to cancel.")
    args: dict = {}
    for name, s in props.items():
        while True:
            label = f"  {name} ({_type_of(s)}{', required' if name in required else ''}): "
            raw = input(label).strip()
            if raw == ":back":
                return None
            if raw == ":json":
                try:
                    obj = json.loads(input("  JSON object: "))
                    if isinstance(obj, dict):
                        return obj
                    print("  must be a JSON object")
                except json.JSONDecodeError as exc:
                    print(f"  invalid JSON: {exc}")
                continue
            if raw == "":
                if name in required:
                    print("  this field is required")
                    continue
                break
            args[name] = parse_value(raw, s)
            break
    return args


def print_result(result) -> None:
    print("\n--- result " + ("(ERROR) " if result.is_error else "") + "---")
    if result.structured_content is not None and not result.is_error:
        print(json.dumps(result.structured_content, indent=2, ensure_ascii=False))
        return
    for block in result.content:
        text = getattr(block, "text", None)
        if text is None:
            print(block)
            continue
        # tool errors carry a JSON object after the "Error executing tool x: " prefix
        _, _, tail = text.partition(": ")
        try:
            print(json.dumps(json.loads(tail), indent=2, ensure_ascii=False))
        except (json.JSONDecodeError, ValueError):
            print(text)


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(ROOT))
    async with Client(params) as client:
        info = client.server_info
        print(f"Connected to {info.name if info else 'server'} {info.version if info else ''}".strip())
        tools = (await client.list_tools()).tools
        while True:
            print_tools(tools)
            choice = input("\nSelect a tool number (or q to quit): ").strip().lower()
            if choice in {"q", "quit", "exit"}:
                break
            if not choice.isdigit() or not 1 <= int(choice) <= len(tools):
                print("Invalid choice.")
                continue
            tool = tools[int(choice) - 1]
            args = ask_arguments(tool)
            if args is None:
                continue
            print(f"\nCalling {tool.name} with {json.dumps(args, ensure_ascii=False)}")
            print_result(await client.call_tool(tool.name, args))
            input("\nPress Enter to continue...")
    print("Connection closed.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, EOFError):
        print("\nClosed.")
