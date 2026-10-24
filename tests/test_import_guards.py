"""Only the gateway's provider adapters (apps/ai/providers/) import an LLM SDK, so every LLM
call goes through `ai.gateway.call` with its checks (decisions.md, "AI: provider-agnostic
gateway with your own keys"). The check reads imports from the syntax tree, so `import x`,
`from x import y`, `from x.y import z` and `importlib.import_module("x")` are all caught."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROVIDERS = ROOT / "apps/ai/providers"
SDKS = {
    "openai",
    "anthropic",
    "groq",
    "cloudflare",
    "google",
    "mistralai",
    "cohere",
    "ollama",
    "litellm",
    "langchain",
    "langchain_openai",
    "langchain_anthropic",
}


def imported_modules(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", None))
            in ("import_module", "__import__")
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            yield str(node.args[0].value)


def sdk_imports(path):
    return [m for m in imported_modules(path.read_text()) if m.split(".")[0] in SDKS]


def python_files():
    for folder in ("apps", "config", "tests"):
        yield from sorted((ROOT / folder).rglob("*.py"))
    yield from sorted(ROOT.glob("*.py"))


def test_only_the_provider_adapters_import_an_llm_sdk():
    offenders = [
        f"{path.relative_to(ROOT)}: {', '.join(found)}"
        for path in python_files()
        if not path.is_relative_to(PROVIDERS) and path != Path(__file__)
        for found in [sdk_imports(path)]
        if found
    ]
    assert offenders == []


def test_the_adapters_do_import_them():
    assert sdk_imports(PROVIDERS / "openai_compatible.py") == ["openai"]
    assert sdk_imports(PROVIDERS / "anthropic_messages.py") == ["anthropic"]


def test_the_check_catches_every_import_form():
    for source in (
        "import openai",
        "import anthropic as a",
        "from openai import OpenAI",
        "from anthropic.types import Message",
        "import importlib\nimportlib.import_module('groq')",
        "__import__('openai')",
    ):
        found = [m for m in imported_modules(source) if m.split(".")[0] in SDKS]
        assert found, source
    assert not [m for m in imported_modules("from . import openai_compatible") if m in SDKS]
