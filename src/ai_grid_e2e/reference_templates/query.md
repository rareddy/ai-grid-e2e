---
command:
- query
summary: Run OpenAI chat inference with a tenant API key.
examples:
- ag query opt-125m --api-key-file .secrets/alice-inference.key --request-file examples/hello.json
- ag query opt-125m --api-key-env ACME_API_KEY --request-file examples/hello.json --stream
guides:
- resource-utilities.md
- api-keys.md
---

The request file must contain a nonempty messages array; `examples/hello.json` is a ready-made one. A missing or unreadable key or request file, or invalid JSON, is reported with the file path (and the JSON line and column), never its contents. If present, its model must match NAME. Supply exactly one API-key reference; key files must be private regular files (mode 0600). Uses tenant.url or --tenant-url directly, with /v1/chat/completions and the model ID in the request body. No UI extra, browser, login, SSO token or session is required or used. --endpoint overrides the inference path and must share the configured tenant gateway's HTTPS origin; /v1 and full chat paths are supported. -i prompts only for a missing gateway URL. Inference identity and access come from the key's subscription. This immediately sends a real request and consumes quota: there is no preview/apply or automatic retry. Redirects are refused. Errors distinguish TLS verification, DNS/connection, timeout, protocol and JSON failures without exposing raw exceptions or payloads. Use the correct gateway certificate/hostname and trusted CA; --insecure is an explicit test-only bypass. Streaming prints JSON events and requires the final [DONE]. Output may be sensitive.

HTTP 429 reports a rate limit and shows a numeric Retry-After delay when supplied.
Recognized token-limit codes/messages identify a token rate limit; generic or empty
responses cannot establish which limit was exceeded. Check subscription token/request
limits and gateway capacity. Arbitrary server messages remain omitted to protect
credentials and request data. Errors go to stderr; piping stdout through jq does
not turn an error into a successful inference response.
