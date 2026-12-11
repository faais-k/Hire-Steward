# ADR-0037 — Explicit hosted key import

The Windows launcher accepts an opt-in `-ImportProviderKeysFromDotEnv` switch for the four hosted AI keys listed in the provider guide. It reads the checkout's existing local `.env` as a bounded file of literal, single-line assignments. It rejects duplicate credential assignments, multiline values, and reparse-point files. The imported values populate the Uvicorn child environment only. Inherited keys retain precedence. The private JSON option remains available independently.

The launcher keeps `--no-env-file` and its existing database and cluster identity preflight. Database URLs, source credentials and feature flags have their established configuration paths. The hosted key import grants no spend, discovery, or submission permission. Provider status and transport errors carry no key value.

An ignored `.env` and a private JSON file both store plaintext locally. The operator restricts file access using Windows permissions. The browser displays where to configure a key and exposes only redacted configuration and connection states. A live model-list check authenticates the key. Separate operator and spend approval apply to inference.

[Provider configuration](../operations/PROVIDER_CONFIGURATION.md) · [Windows operations](../operations-deployment.md#opt-in-automation-configuration)
