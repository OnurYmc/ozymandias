"""LLM provider interface. Add a new provider class and register it in PROVIDERS to migrate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Protocol

import httpx

from .config import DATA_DIR, load_config


# The server runs without a console (pythonw). A console program started from it would pop
# up its own window, and so would every helper that program starts. This flag gives the child
# a hidden console instead, which its own children inherit.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class LLMError(RuntimeError):
    pass


class Provider(Protocol):
    chat_model: str
    embed_model: str

    def chat_json(self, system: str, prompt: str, schema: dict) -> dict: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaProvider:
    def __init__(self, cfg: dict):
        self.base_url = cfg.get("base_url", "http://localhost:11434").rstrip("/")
        self.chat_model = cfg["chat_model"]
        self.embed_model = cfg["embed_model"]
        self.client = httpx.Client(timeout=600)

    def _start_server(self) -> bool:
        """Launch `ollama serve` in the background and wait for it to answer."""
        exe = shutil.which("ollama")
        if not exe:
            candidate = os.path.join(
                os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"
            )
            exe = candidate if os.path.exists(candidate) else None
        if not exe:
            return False
        subprocess.Popen(
            [exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        for _ in range(30):
            time.sleep(1)
            try:
                if self.client.get(f"{self.base_url}/api/version", timeout=3).status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
        return False

    def _post(self, path: str, body: dict) -> dict:
        try:
            try:
                resp = self.client.post(f"{self.base_url}{path}", json=body)
            except httpx.ConnectError:
                # Ollama is not running (its own auto-start can fail): start it and retry once.
                if not self._start_server():
                    raise
                resp = self.client.post(f"{self.base_url}{path}", json=body)
            resp.raise_for_status()
            return resp.json()
        except httpx.ConnectError as exc:
            raise LLMError(
                f"Cannot reach Ollama at {self.base_url} and could not start it (`ollama serve`)"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Ollama error {exc.response.status_code}: {exc.response.text}") from exc

    def chat_json(self, system: str, prompt: str, schema: dict) -> dict:
        body = {
            "model": self.chat_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.3, "num_ctx": 8192},
        }
        last: Exception | None = None
        for _ in range(2):
            content = self._post("/api/chat", body)["message"]["content"]
            try:
                return json.loads(content)
            except json.JSONDecodeError as exc:
                last = exc
        raise LLMError(f"Model returned invalid JSON twice: {last}")

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 64):
            data = self._post(
                "/api/embed", {"model": self.embed_model, "input": texts[i : i + 64]}
            )
            out.extend(data["embeddings"])
        return out


class ClaudeCodeProvider:
    """Runs Claude through the Claude Code CLI (`claude -p`), which uses the Claude
    subscription login on this machine instead of an API key. Chat only: no embeddings."""

    embed_model = ""

    def __init__(self, cfg: dict):
        self.chat_model = cfg.get("model", "opus")
        self.effort = cfg.get("effort")
        self.timeout = cfg.get("timeout_seconds", 900)
        self.exe = shutil.which("claude")
        if not self.exe:
            raise LLMError("The `claude` command was not found on PATH. Install Claude Code.")
        # A neutral working directory keeps project files and memory out of the run.
        self.cwd = DATA_DIR / "claude-code"
        self.cwd.mkdir(parents=True, exist_ok=True)

    def chat_json(self, system: str, prompt: str, schema: dict) -> dict:
        cmd = [
            self.exe, "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--model", self.chat_model,
            "--system-prompt", system,
            "--tools", "",                 # pure text task: no file, shell or web tools
            "--strict-mcp-config",         # no MCP servers
            "--no-session-persistence",
        ]
        if self.effort:
            cmd += ["--effort", self.effort]
        # Without an API key in the environment, Claude Code uses the subscription login.
        env = {
            k: v for k, v in os.environ.items()
            if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
        }
        try:
            run = subprocess.run(
                cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                timeout=self.timeout, cwd=self.cwd, env=env,
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"Claude Code did not answer within {self.timeout}s") from exc
        try:
            out = json.loads(run.stdout)
        except json.JSONDecodeError:
            detail = (run.stderr or run.stdout).strip()[:400]
            raise LLMError(f"Claude Code failed (exit {run.returncode}): {detail}") from None
        if out.get("is_error"):
            raise LLMError(f"Claude Code error: {str(out.get('result'))[:400]}")
        structured = out.get("structured_output")
        if not isinstance(structured, dict):
            raise LLMError(
                f"Claude Code returned no structured output: {str(out.get('result'))[:400]}"
            )
        return structured

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise LLMError("The claude-code provider cannot embed; keep [llm] on a provider that can.")


PROVIDERS = {"ollama": OllamaProvider, "claude-code": ClaudeCodeProvider}


def _build(cfg: dict) -> Provider:
    try:
        return PROVIDERS[cfg["provider"]](cfg)
    except KeyError:
        raise LLMError(f"Unknown LLM provider '{cfg.get('provider')}'") from None


def get_provider() -> Provider:
    """The bulk provider: embeddings and story labelling."""
    return _build(load_config()["llm"])


def get_analyst() -> Provider:
    """The provider for the daily reading, predictions and scoring. Falls back to the bulk
    provider when config.toml has no [analyst] section."""
    cfg = load_config()
    return _build(cfg["analyst"]) if "analyst" in cfg else _build(cfg["llm"])
