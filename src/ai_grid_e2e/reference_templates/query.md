---
command:
- query
summary: Call a model with an API key (OpenAI chat).
examples:
- '# Send examples/hello.json to a model'
- ag query opt-125m --api-key-file .secrets/alice-inference.key --request-file examples/hello.json
- '# Key from a variable, streamed output'
- ag query opt-125m --api-key-env ACME_API_KEY --request-file examples/hello.json --stream
---

- Sends one real OpenAI chat request to `tenant.url` (or `--tenant-url`) and prints the JSON response. It uses quota and is not retried.
- The request file needs a `messages` array; `examples/hello.json` is ready to use.
- Needs only the API key: no login, session or browser.
- Key files must be private (`chmod 600`).
- HTTP 429 means a rate or token limit; check the subscription's limits.
