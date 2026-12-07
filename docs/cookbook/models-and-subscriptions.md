# Models and subscriptions

Deploy a model, then grant a company's group access with a token limit. Runs as the
provider admin.

## Deploy a model

```bash
ag list clusters --type inference                    # where models can run

# Interactive: pick clusters and serving preset
ag deploy model acme-smollm2 --uri hf://HuggingFaceTB/SmolLM2-135M-Instruct -i

# Unattended, CPU preset
ag deploy model acme-smollm2 --uri hf://HuggingFaceTB/SmolLM2-135M-Instruct \
  --target-cluster inference-east \
  --base-ref v3-6-0-kserve-config-llm-template-cpu --apply

ag get model acme-smollm2 --as provider -o json      # check it is serving
```

`model/NAME deployed` means saved; wait until the model reports ready before calling it.
Without `--base-ref` or `--image`, the GPU (NVIDIA vLLM) image is used and clusters
without GPUs are refused.

## Scale or change it

```bash
ag patch model acme-smollm2 -p '{"spec":{"replicas":2}}' --apply
```

## Give a company access

```bash
ag create subscription acme-standard --organization acme-corp \
  --group users --model acme-smollm2 \
  --token-limit 10000 --window 1m --apply
```

- Users in group `users` of `acme-corp` can now create keys for it.
- No limit: `--unlimited` instead of `--token-limit/--window`.
- Several models: repeat `--model`. Several groups: repeat `--group`.
- The reported ID has a generated suffix; commands accept the ID or `acme-standard`.

```bash
ag list subscriptions --as provider
ag patch subscription acme-standard -p '{"spec":{"priority":1}}' --apply
```

Commands: [deploy model](../cli/ag-deploy-model.md) ·
[patch model](../cli/ag-patch-model.md) ·
[create subscription](../cli/ag-create-subscription.md) ·
[patch subscription](../cli/ag-patch-subscription.md)
