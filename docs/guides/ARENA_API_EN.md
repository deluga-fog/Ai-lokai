# Desktop Arena API

Arena is a separate cloud provider for Desktop B1. It is disabled by default and is not the legacy standalone `4_START_ARENA.bat`. Windows and a running Desktop build with Windows Credential Manager support are required.

## Connect

1. Create an Arena key in the official account portal. Do not send it in chat, an issue, logs, or project files.
2. In Desktop, open **Cloud models · Arena** and save the key using the protected field. The key is stored in Windows Credential Manager for the current user; the interface and JSON configuration cannot read it back.
3. Set the model ID (for example, `arena-auto`), the daily request count, and output-token limits. Enter the local reservation and USD limits per request, turn, and day. The following conditions must hold to enable the provider: `reservation per request > 0`, `turn limit ≥ reservation per request`, and `daily limit ≥ turn limit`.
4. Read the warning, explicitly consent to data transfer and possible paid requests, then save and enable Arena. Enabling it requires a saved key, an available ledger, and a valid configuration. To disable the provider, clear its selection and save the settings.

Field limits: 1–100 requests per day; 32–8192 output tokens per request; 32–131072 per day (the daily limit cannot be below the per-request limit). Monetary values are in USD, support up to six decimal places, and cannot exceed 1000. Requests go to the fixed official endpoint `https://api.arena.ai/v1`.

## Data transfer and costs

When Arena is selected, Desktop sends request data to an external HTTPS API. Context/history, required instructions, and attachments may leave this computer. Do not send sensitive data unless permitted by your policy and the service terms. Model availability and pricing are controlled by the Arena account portal.

The local ledger records reservations and the final status, model, and exact usage/cost when reported by the provider. It does not store message text, attachments, the key, or error contents. An uncertain or unfinished request blocks new requests until reconciled. The app limits request counts and response tokens and accounts for reported prices, but a local USD reservation is **not a guaranteed hard spending cap**: the actual price of a request may exceed it, and an unknown price is not zero. Set a hard spending limit in the Arena account portal and check charges there.

## Key storage and limitations

Windows Credential Manager stores the key for the current user and protects it at rest, but it is not a sandbox: other code running with the same user permissions may be able to access an active session or secret. Do not run untrusted code. Do not use the legacy `ARENA_API_KEY` environment-variable or CLI method; Desktop keys must be entered only in the Arena form.

If Windows Credential Manager is unavailable, secure Desktop access is disabled. Provider status, settings-restore, and key-management controls belong to Desktop Arena and do not delete or change chat history. Tests with a synthetic provider do not confirm that the real API, a particular model, or a pricing tier is available. Do not perform a paid test without explicit consent and oversight of the account portal.
