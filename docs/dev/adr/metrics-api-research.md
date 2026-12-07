# Metrics and usage API findings

Implementation follow-up: [ag get usage](../../cli/ag-get-usage.md) now reads recorded usage metrics
and selected log attributes through the CPA relay described below.

Source inspection on 2026-11-08. These are API findings, not implemented `ag`
commands or new live acceptance results. Provider source revisions were checked
against current `main`; the tenant findings use the pinned dashboard revision and
the local MaaS source snapshot already used for utility contract research.

## Cloud provider admin

The provider console exposes an authenticated, provider-admin-only Perses relay at
`/perses/api/`. This is an existing console HTTP API suitable for staying within
the CPA boundary. Its allowlist includes:

| Data | Console path |
| --- | --- |
| Prometheus instant query | `/perses/api/proxy/projects/{project}/datasources/{datasource}/api/v1/query` |
| Prometheus range query | `/perses/api/proxy/projects/{project}/datasources/{datasource}/api/v1/query_range` |
| Loki instant query | `/perses/api/proxy/projects/{project}/datasources/{datasource}/loki/api/v1/query` |
| Loki range query | `/perses/api/proxy/projects/{project}/datasources/{datasource}/loki/api/v1/query_range` |

The relay permits GET or form-encoded POST for queries; datasource configuration
can further restrict supported methods and paths. The relay restricts the project,
datasources and paths; it is not a generic backend proxy. `GET /api/v1/config`
reports `data.monitoring.enabled` and `data.monitoring.persesProject`. Provider
authentication is required; a tenant inference API key does not grant access.
Sources: [BFF routes][provider-app], [relay implementation][provider-relay],
[configuration response][provider-config].

There is no stable `ai_grid.v1` metrics RPC in the inspected provider backend.
The draft `Grid.GetOverview` contract describes live/demo metrics but is not proof
of an implemented production endpoint. Sources: [stable contracts][provider-proto],
[draft grid contract][provider-draft].

Historical deployment evidence on November 7 verified usage records through this
same console/Perses path with project `redhat-ods-monitoring`, datasource
`usage-logs-all`, and Loki queries. That does not establish every current query or
tenant authorization case. See [recorded verification][usage-verification].

## Tenant admin and tenant user

The MaaS portal BFF has `GET /api/v1/usage-dashboards`, also mounted beneath its
`/maas` application prefix. In the configured Grid gateway this corresponds to
`/maas-portal/maas/api/v1/usage-dashboards`.

This endpoint authenticates the request identity and resolves MaaS `whoami`
before reading dashboard definitions. Ordinary authenticated users receive
`dashboard-5-maas-usage-logs`; callers whose resolved `IsAdmin` is true additionally
receive `dashboard-4-maas-usage-logs-admin`. The response is dashboard configuration,
not token counts or time-series samples. It is not an inference API-key endpoint.
Sources: [routes][tenant-routes], [handler][tenant-handler],
[dashboard repository][tenant-repository].

No separate tenant-facing usage-summary, token-consumption or remaining-quota API
was found in the inspected MaaS API OpenAPI or portal BFF routes. Existing model
and subscription inventories are not measured usage. This is a finding about the
inspected contracts, not proof that all later versions lack such an endpoint.
Sources: [MaaS API OpenAPI][maas-openapi], [portal route registration][tenant-routes].

MaaS also contains a Loki tenancy proxy supporting `/loki/api/v1/query` and
`/loki/api/v1/query_range`. It is observability infrastructure, with Kubernetes
TokenReview authentication and user-filter rewriting. Its existence does not
establish a supported tenant-admin HTTP API through the portal gateway or prove
company-admin cross-user visibility. Calling the internal service directly would
exceed this repository's agreed provider/tenant API boundary. Establish a supported
public proxy route and authorization contract before adding a tenant metrics utility.
Sources: [proxy implementation][tenant-proxy], [proxy authentication][tenant-auth].

Component `/metrics` scrape endpoints and Limitador counters likewise are not
tenant-admin APIs. They belong to the monitoring collection path, and presence of
counters does not prove secure per-user or per-organization attribution.
Source: [MaaS observability documentation][maas-observability].

## Validation limits

This investigation read source and previous deployment evidence. It made no live
metrics requests, created no resource, and executed no inference. No CLI changes
or new dependencies are needed for these findings. Tenant live authorization and
exposed datasource-query routing remain unverified.

[provider-app]: https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/1e7b8598e98c52090ed7749de44a0fedf7af36ab/bff/internal/api/app.go
[provider-relay]: https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/1e7b8598e98c52090ed7749de44a0fedf7af36ab/bff/internal/perses/perses.go
[provider-config]: https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/1e7b8598e98c52090ed7749de44a0fedf7af36ab/bff/internal/api/configinfo.go
[provider-proto]: https://github.com/ai-grid-cloud/ai-grid-provider-backend/tree/c5134449f3279abe66caa91797f648afd884a568/proto/ai_grid/v1
[provider-draft]: https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/c5134449f3279abe66caa91797f648afd884a568/proto/ai_grid/draft/v1/grid_service.proto
[usage-verification]: ../../../ai-grid-work-notes/notes/2026-11-07-provider-usage-forwarding-workaround-verified.md
[tenant-routes]: https://github.com/opendatahub-io/odh-dashboard/blob/806ff64d711b15b3f8066464bb3e05f82aca7050/packages/maas/bff/internal/api/app.go
[tenant-handler]: https://github.com/opendatahub-io/odh-dashboard/blob/806ff64d711b15b3f8066464bb3e05f82aca7050/packages/maas/bff/internal/api/usage_dashboards_handler.go
[tenant-repository]: https://github.com/opendatahub-io/odh-dashboard/blob/806ff64d711b15b3f8066464bb3e05f82aca7050/packages/maas/bff/internal/repositories/usage_dashboards.go
[maas-openapi]: https://github.com/opendatahub-io/models-as-a-service/blob/main/maas-api/openapi3.yaml
[tenant-proxy]: https://github.com/opendatahub-io/models-as-a-service/blob/main/deployment/components/observability/usage-logs/dsci-managed/proxy/main.py
[tenant-auth]: https://github.com/opendatahub-io/models-as-a-service/blob/main/deployment/components/observability/usage-logs/dsci-managed/proxy/auth.py
[maas-observability]: https://github.com/opendatahub-io/models-as-a-service/blob/main/docs/content/observability/index.md
