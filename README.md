# LATTICE-BRAIN (`braind`)

Standalone, local-first reasoning, **Portals**, **BOSS-Lite**, and **2-Tier Scoped Memory** sidecar designed to boost commercial and local AI agents (Claude Code, OpenAI Codex, Grok Build, stock T3 Code, Ollama/SGLang).

- **Zero external infrastructure:** 1 Python process + 1 SQLite WAL database (`brain.db`) + plain Markdown Working Set files (`MEMORY.md`, `DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md`).
- **Provider-agnostic:** Configure OpenAI, Anthropic, xAI/Grok, Ollama, LM Studio, vLLM/SGLang, or any external OpenAI-compatible API identically in `~/.lattice-brain/config.yaml`.

## Quickstart

```bash
cd LATTICE-BRAIN
pip install -e ".[dev]"

# Initialize ~/.lattice-brain/ and print MCP client config
braind init --emit-skill

# Verify SQLite WAL + CHECK schema integrity
braind doctor

# Inspect live state
braind status --json
```

## Plug into Stock T3 Code / Claude Code / Codex / OpenHarness (Mode A — MCP Sidecar)

Add to `.mcp.json` (or your MCP client config):

```json
{
  "mcpServers": {
    "lattice-brain": {
      "command": "braind",
      "args": ["mcp"]
    }
  }
}
```

## Local Telemetry & Event Stream (for Operator Inspection / Future T3 Brain Rail)

```bash
braind serve-events --port 7421
# GET http://127.0.0.1:7421/health
# GET http://127.0.0.1:7421/api/status
# GET http://127.0.0.1:7421/api/events?stream=1
```

## Run Full Verification & Adversarial Stress Suite

```bash
pytest -v
```
