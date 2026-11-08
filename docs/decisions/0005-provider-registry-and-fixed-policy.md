# 0005: Provider registry and a fixed policy

Status: accepted

## Context

Only the local Ollama model is used today, but the thesis may compare other models later. The rule that confidential papers and unreviewed papers never leave the Mac must hold for any backend.

## Decision

Backends are registered by name in `thesis_agent/providers/registry.py` and chosen with `provider` in `config/pipeline.yaml`. Providers import only `core`. The confidentiality and budget policy lives in `thesis_agent/core/policy.py` and is not part of a provider: a provider that reports `remote` is refused for confidential or unreviewed papers and while the monthly cap is 0.

## Consequences

- A new backend is one file plus one `register` line.
- A new backend cannot bypass the policy, however it is written.
- The model list in the page still shows Ollama models only.
