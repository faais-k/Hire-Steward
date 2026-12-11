# AI provider configuration

Hire-Steward starts in deterministic local mode. Matching and drafting work without a provider credential. The installed Fieldwork release accepts settings from its process environment. The automation build also accepts a private JSON file and adds a connection check in **AI & Usage**.

## Store credentials locally

Keep provider keys in the launcher process environment or in a private file outside the checkout, evidence storage, and ordinary backups. Restrict the file to your Windows account using NTFS permissions. The application reads JSON values directly, so the file is plaintext at rest. Use a private directory on an encrypted local drive if your device supports one.

| Setting | Purpose |
| --- | --- |
| `HIRE_STEWARD_GROQ_API_KEY` | Groq API credential |
| `HIRE_STEWARD_GEMINI_API_KEY` | Gemini API credential |
| `HIRE_STEWARD_OPENAI_API_KEY` | OpenAI API credential |
| `HIRE_STEWARD_ANTHROPIC_API_KEY` | Anthropic API credential |
| `HIRE_STEWARD_OLLAMA_BASE_URL` | Literal HTTP loopback endpoint. Defaults to `http://127.0.0.1:11434`. |
| `HIRE_STEWARD_OLLAMA_MODEL` | Installed local model tag. Defaults to `llama3.2:1b`. |

Use those exact names as JSON keys with string values. Include only the settings you use. Supply an absolute path with `-ProviderConfigFile` or `HIRE_STEWARD_PROVIDER_CONFIG_FILE`. Inherited variables take precedence over the file even when explicitly empty. The launcher runs Uvicorn with `--no-env-file`. By default it takes hosted keys only from the process environment or an explicitly selected provider file. [Windows launch and rollout](../operations-deployment.md#opt-in-automation-configuration).

### Use a key already in the ignored `.env`

From the automation checkout, use the explicit launcher switch below. It reads only the four hosted API key assignments and applies them to the app child process. Inherited keys take precedence. Use one assignment per line with an optional matching quote pair. The import rejects ambiguous or multiline values. The existing database identity check, external action opt-ins and spend approvals still apply. The provider JSON option and the `.env` option are mutually exclusive.

```powershell
./start-workspace.ps1 -ImportProviderKeysFromDotEnv
```

Keep existing PostgreSQL and Redis values and storage paths when editing `.env`. Restrict access to the file to your own Windows account and keep it out of synchronized or shared folders. The installed Fieldwork release predates this import switch.

### Use the private JSON file

```powershell
./start-workspace.ps1 -ProviderConfigFile (Join-Path $env:LOCALAPPDATA 'HireSteward/private/providers.json')
```

Rotate a key in its provider account, replace the value in the same private location, and restart the launcher. Remove the value from both sources to disable that credential, or set an explicit empty process variable to mask the file. Revoke obsolete keys in the provider account. Keep provider keys out of command history, Git and the browser.

Set up Gmail using its separate Desktop OAuth client and send consent. For a controlled Lever posting, supply the employer-issued key and posting fingerprints privately in the launch environment. Neither credential is imported by the hosted AI switch. [Gmail connection](../gmail-connection.md) · [Controlled Lever setup](../lever-postings-submission.md).

## Check the connection

Open **AI & Usage** and select **Check connection** for a configured provider. The check sends one credential-bearing metadata request to the fixed provider endpoint. Ollama uses loopback to check cloud status and the installed model. No prompt, application document, or candidate profile is sent. [Groq model API](https://console.groq.com/docs/api-reference#models-list) · [Gemini models](https://aistudio.google.com/api-reference/models) · [OpenAI models](https://developers.openai.com/api/reference/resources/models/methods/list) · [Claude models](https://platform.claude.com/docs/en/api/models/list) · [Ollama models](https://docs.ollama.com/api/tags).

| Result | Meaning |
| --- | --- |
| `NOT_CONFIGURED` | The applicable configuration is absent or invalid. |
| `CONFIGURED_UNVERIFIED` | A key or local model configuration was detected. |
| `VERIFIED` | The model metadata check succeeded. Inference remains untested. |
| `UNAVAILABLE` | The endpoint, response or installed local model could not be verified. |
| `AUTH_FAILED` | The provider rejected the credential or its access. |
| `RATE_LIMITED` | The provider throttled the check. Wait before retrying. |

The connection result applies to that check. Paid inference uses separate policy and spend approval. The workbench offers Groq public-requirement ranking only with the independent hosted-draft switch and approval of one estimated request. It assembles the resume locally. Other hosted adapters have separate transport contracts. For installed Ollama, set `OLLAMA_NO_CLOUD=1` on the daemon and choose the matching installed local tag in Hire-Steward. [Operating modes and provider switches](../operations-deployment.md#opt-in-automation-configuration).
