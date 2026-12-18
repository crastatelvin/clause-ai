# Providers and bring-your-own-key (BYOK) connections

ClauseAI runs with local models and **strict offline mode by default**
(`app.offline: true` in `config/app.yaml`). Providers added through the web UI
or the provider API are stored in the existing `settings` table, and online
providers require an explicit per-provider approval before contract text can
leave the machine.

## Built-in provider catalogue

Presets live in `engine/clauseai/llm/presets.py`. They are data only and make
no network calls until an administrator saves and activates one.

| Preset | Wire protocol | Endpoint |
|---|---|---|
| `ollama` | Ollama native | `http://127.0.0.1:11435` (local) |
| `llamacpp` | OpenAI-compatible | `http://127.0.0.1:8080/v1` (local) |
| `openai` | OpenAI-compatible | `https://api.openai.com/v1` |
| `anthropic` | Anthropic Messages (native) | `https://api.anthropic.com/v1` |
| `gemini` | Google Generative Language (native) | `https://generativelanguage.googleapis.com/v1beta` |
| `azure_openai` | OpenAI-compatible (`api-key` header) | your Azure deployment URL |
| `openrouter` | OpenAI-compatible | `https://openrouter.ai/api/v1` |
| `groq` | OpenAI-compatible | `https://api.groq.com/openai/v1` |
| `mistral` | OpenAI-compatible | `https://api.mistral.ai/v1` |
| `deepseek` | OpenAI-compatible | `https://api.deepseek.com/v1` |
| `xai` | OpenAI-compatible | `https://api.x.ai/v1` |
| `together` | OpenAI-compatible | `https://api.together.xyz/v1` |
| `fireworks` | OpenAI-compatible | `https://api.fireworks.ai/inference/v1` |
| `perplexity` | OpenAI-compatible | `https://api.perplexity.ai` |
| `cohere` | OpenAI-compatible | `https://api.cohere.com/compatibility/v1` |
| `cerebras` | OpenAI-compatible | `https://api.cerebras.ai/v1` |
| `moonshot` | OpenAI-compatible | `https://api.moonshot.ai/v1` |
| `qwen` | OpenAI-compatible | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` |
| `zhipu` | OpenAI-compatible | `https://open.bigmodel.cn/api/paas/v4` |
| `minimax` | OpenAI-compatible | `https://api.minimax.io/v1` |
| `nebius` | OpenAI-compatible | `https://api.studio.nebius.ai/v1` |
| `sambanova` | OpenAI-compatible | `https://api.sambanova.ai/v1` |
| `custom` | OpenAI-compatible | any endpoint you supply |

Anthropic and Gemini have native adapters (`engine/clauseai/llm/anthropic.py`,
`gemini.py`) for chat, streaming, schema/tool output, and (for Gemini)
embeddings. Every other hosted vendor uses the shared OpenAI-compatible adapter
with optional custom auth header and `api-version` query parameter. A provider
not in the table can be connected through `custom` if it exposes an
OpenAI-compatible `/chat/completions` endpoint.

## Security model

- **Offline default.** `SettingsLoader` still rejects any enabled non-loopback
  provider when `app.offline` is true. Saving an online provider requires
  `allow_online: true`; the API then switches the persisted app override to
  `offline: false`. Removing the last active online provider restores
  `offline: true` automatically, or the operator can restore offline-only mode
  from the Providers panel when no online provider is active.
- **API keys never travel back.** `GET /api/v1/providers` returns
  `has_api_key` and a masked `api_key_hint` (last four characters) only.
  Update requests with a blank key preserve the stored key; `clear_api_key`
  removes it.
- **Encryption at rest.** Keys are sealed with AES-256-GCM through the existing
  `cryptography` dependency. The key file lives at
  `data/keys/provider.key` with mode `0600`; the encrypted envelope is stored
  in the `settings` table under key `models`. Plaintext keys are never logged
  or returned. Provider mutations are audited without key material.
- **Admin only.** Provider mutations use the same `AdminOrLoopback` + CSRF
  guard as settings and rule-pack imports. In `local` and `lan` modes a
  non-admin or non-CSRF request is rejected.
- **Runtime application.** Saving providers or routing refreshes the API
  router immediately; the worker reloads persisted configuration at the start
  of each job, so no restart is needed.

## API summary

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/providers` | Catalogue, configured providers, task routing, offline state |
| `POST` | `/api/v1/providers` | Add a provider (`preset`, optional `base_url`, `api_key`, `allow_online`) |
| `PUT` | `/api/v1/providers/routing` | Route `analysis`, `section`, `chat`, `embeddings` to provider/model pairs |
| `POST` | `/api/v1/providers/{id}/test` | Probe reachability and list models (blocked in offline mode for external providers) |
| `PUT` | `/api/v1/providers/{id}` | Update label, endpoint, key, availability, advanced headers |
| `DELETE` | `/api/v1/providers/{id}` | Remove a stored provider not defined in `config/models.yaml` |
| `POST` | `/api/v1/providers/offline` | Restore offline-only mode when no online provider is active |
| `GET` | `/api/v1/health/providers` | Configuration-level provider status without network probes |

## Web UI

Settings → **Providers** shows the offline/online banner, configured provider
cards with Test/Edit/Remove actions, an Add provider dialog with all presets
and a mandatory consent checkbox for online endpoints, and a task-routing grid
for choosing a provider and model per task. Test results list discovered model
ids and feed the routing model suggestions; model ids remain free text so new
vendors work without an upgrade.

## Offline verification

`scripts/isolated/offline_scan.sh` still fails on non-loopback runtime URLs; the
only explicit external hosts allowlisted are the BYOK preset endpoints in
`engine/clauseai/llm/presets.py`. The committed `config/models.yaml` remains
loopback-only, the `offline` default remains `true`, and `make offline-check`
continues to block egress actively during its run.
