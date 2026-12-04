---
command:
- create
- subscription
summary: Create an organization subscription with model access and token limits.
examples:
- ag create subscription acme-standard --organization acme-corp -i
- ag create subscription acme-standard --organization acme-corp --groups-from-keycloak -i
- ag create subscription acme-standard --organization acme-corp --group research --model
  opt-125m --token-limit 1000 --window 1m --dry-run
guides:
- subscriptions.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Subscription
  metadata:
    name: acme-standard
    organization: acme-corp
  spec:
    groups:
    - research
    models:
    - opt-125m
    tokenLimit: 1000
    window: 1m
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and CPA for organization/model lookup and
subscription creation. Preview is the default; add --apply to save, or --dry-run
to suppress interactive apply confirmation. Saving the catalog does not establish
quota/entitlement propagation.

NAME is a requested base of at most 49 characters: the provider appends a generated
suffix and returns the final ID, which the result reports as Subscription ID. The
requested name is kept as the openshift.io/display-name annotation, so later get,
patch and remove commands accept it as well as the ID.

Supply group names with repeated --group flags or spec.groups in a resource file.
With -i and no supplied groups, enter comma-separated names. Names must match token
groups; default creation does not connect to Keycloak or validate directory definitions.
Repeat --model as needed. Supply --token-limit/--window or explicit --unlimited.

CPA takes bare group names plus the organization UUID and qualifies its internal
managed-policy subjects as ORGANIZATION_UUID/group-name. Readback validates those
exact subjects independently of the token identity contract, along with model
references and the subscription settings. Matching existing entries are reused
without writes; catalog verification does not establish live entitlement.

Add --groups-from-keycloak to discover group definitions from the organization's
linked local realm. With -i, select from the complete dynamic list; otherwise supply
--group names to validate. With -f, supply spec.groups in the document and keep
--groups-from-keycloak as a separate execution option. --realm disambiguates local realms only for this lookup.
Discovery failures stop creation. This option needs separate limited read credentials:
AI_GRID_DIRECTORY_READ_TOKEN, a dedicated --token-env, or
--client-id/--auth-realm/--client-secret-env. It never falls back to the general
admin token, admin password or bootstrap Secret. A configured Keycloak alone does
not enable discovery. The reusable subscription library receives explicit groups
and uses CPA only.
