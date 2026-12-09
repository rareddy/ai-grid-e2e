"""In-memory Keycloak fixtures; no real service or credentials."""

import base64
import copy
import json
import re
from typing import Any

import httpx

from ai_grid_e2e.broker_secrets import KEY, MANAGED_BY, BrokerSecret
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.realm import importer_mappers
from ai_grid_e2e.keycloak.users import USER_MARKER
from ai_grid_e2e.subscriptions import SUBSCRIPTION_MARKER

BASE = "https://keycloak.test/auth"
COMPANY = "/admin/realms/qe-example"
SHARED = "/admin/realms/saas"
# Updated in place so the client listed under ``/clients`` sees the same change.
CLIENT_RESOURCE = re.compile(r"/clients/[^/]+$")


class Server:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {
            SHARED: {"realm": "saas", "organizationsEnabled": True},
            SHARED + "/users/profile": {"unmanagedAttributePolicy": "ADMIN_EDIT"},
            SHARED + "/organizations": [],
            SHARED + "/identity-provider/instances": [],
        }
        self.writes: list[tuple[str, str, Any]] = []
        self.fail_path: str | None = None
        self.expected_token = "secret-admin-token"
        self.read_token: str | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        allowed = {"Bearer " + self.expected_token}
        if self.read_token is not None and request.method == "GET":
            allowed.add("Bearer " + self.read_token)
        assert request.headers["Authorization"] in allowed
        path = request.url.path.removeprefix("/auth")
        if request.method == "GET":
            if path not in self.data:
                return httpx.Response(404)
            body = self.data[path]
            if path.endswith("/clients") and "clientId" in request.url.params:
                body = [c for c in body if c["clientId"] == request.url.params["clientId"]]
            if "first" in request.url.params:
                start = int(request.url.params["first"])
                body = body[start : start + int(request.url.params["max"])]
            return httpx.Response(200, json=body)
        payload = json.loads(request.content) if request.content else None
        if path == self.fail_path:
            return httpx.Response(500, text="secret-error-body")
        self.writes.append((request.method, path, payload))
        if request.method == "PUT" and "/organizations/" in path and "/identity-providers/" in path:
            collection, alias = path.rsplit("/", 1)
            entry = next(item for item in self.data[collection] if item["alias"] == alias)
            entry["organizationLinks"] = [payload]
            self.data[path] = entry
            return httpx.Response(204)
        if request.method == "DELETE":
            if path in self.data:
                for key in list(self.data):
                    if key == path or key.startswith(path + "/"):
                        del self.data[key]
            # Remove the resource from collection representations too.
            for key, value in self.data.items():
                if isinstance(value, list) and path.startswith(key + "/"):
                    suffix = path[len(key) + 1 :]
                    if "/" not in suffix:
                        value[:] = [
                            item
                            for item in value
                            if (
                                item.get("name")
                                if key.endswith("/roles")
                                else item.get("id", item.get("alias"))
                            )
                            != suffix
                        ]
            if "/identity-provider/instances/" in path:
                alias = path.rsplit("/", 1)[1]
                for key, value in self.data.items():
                    if key.endswith("/identity-providers"):
                        value[:] = [item for item in value if item["alias"] != alias]
            return httpx.Response(204)
        if path == "/admin/realms":
            root = "/admin/realms/" + payload["realm"]
            self.data[root] = payload
            self.data[root + "/clients"] = []
            self.data[root + "/users/profile"] = {"attributes": [{"name": "email"}]}
        elif path.endswith("/clients"):
            payload["id"] = "broker-id"
            self.data[path].append(payload)
            self.data[path + "/broker-id"] = payload
            self.data[COMPANY + "/clients/broker-id/default-client-scopes"] = [
                {"id": name, "name": name} for name in ("profile", "email")
            ]
            for name in ("profile", "email"):
                self.data[COMPANY + "/client-scopes/" + name + "/protocol-mappers/models"] = []
            self.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = []
            self.data[COMPANY + "/clients/broker-id/client-secret"] = {"value": "broker-secret"}
            self.data[COMPANY + "/clients/broker-id/roles"] = []
        elif path.endswith("/roles"):
            payload.update({"id": "role-" + payload["name"], "clientRole": True})
            self.data[path].append(payload)
            self.data[path + "/" + payload["name"]] = payload
            self.data[path + "/" + payload["name"] + "/users"] = []
            self.data[path + "/" + payload["name"] + "/groups"] = []
        elif path.endswith("/organizations"):
            payload["id"] = "actual-generated-org-id"
            self.data[path].append(payload)
            self.data[path + "/actual-generated-org-id"] = payload
            self.data[path + "/actual-generated-org-id/identity-providers"] = []
            self.data[path + "/actual-generated-org-id/members"] = []
        elif path.endswith("/instances"):
            self.data[path].append(payload)
            self.data[path + "/" + payload["alias"]] = payload
            self.data[path + "/" + payload["alias"] + "/mappers"] = []
        elif path.endswith("/identity-providers"):
            self.data[path].append({"alias": payload})
        elif request.method == "PUT":
            if (
                path in (COMPANY, SHARED)
                or "/organizations/" in path
                or CLIENT_RESOURCE.search(path)
            ):
                self.data[path].update(payload)
            else:
                self.data[path] = payload
        else:
            payload["id"] = "mapper-" + str(len(self.data[path]))
            self.data[path].append(payload)
            self.data[path + "/" + payload["id"]] = payload
        return httpx.Response(204)


class UserServer(Server):
    def __init__(self) -> None:
        super().__init__()
        self.drop_owner = False
        self.requests: list[tuple[str, str]] = []
        self.data[COMPANY + "/groups"] = []
        self.group_sequence = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/auth")
        self.requests.append((request.method, path))
        group_root = COMPANY + "/groups"
        if "/role-mappings/clients/" in path:
            key = path.removesuffix("/composite")
            if request.method == "GET":
                roles = list(self.data.get(key, []))
                if path.endswith("/composite") and "/users/" in path:
                    # Effective roles include those mapped onto the user's groups.
                    owner, client = key.split("/role-mappings/clients/")
                    for group in self.data.get(owner + "/groups", []):
                        inherited = (
                            COMPANY + "/groups/" + group["id"] + "/role-mappings/clients/" + client
                        )
                        roles += [r for r in self.data.get(inherited, []) if r not in roles]
                return httpx.Response(200, json=roles)
            if request.method == "DELETE":
                roles = json.loads(request.content)
                self.writes.append(("DELETE", path, copy.deepcopy(roles)))
                removed = {role["id"] for role in roles}
                self.data[key] = [
                    role for role in self.data.get(key, []) if role["id"] not in removed
                ]
                return httpx.Response(204)
            if request.method == "POST":
                roles = json.loads(request.content)
                self.writes.append(("POST", path, copy.deepcopy(roles)))
                self.data.setdefault(key, []).extend(roles)
                owner = path.split("/role-mappings/")[0]
                kind = "/groups" if "/groups/" in owner else "/users"
                for role in roles:
                    self.data[COMPANY + "/clients/broker-id/roles/" + role["name"] + kind].append(
                        self.data[owner]
                    )
                return httpx.Response(204)
        if request.method == "POST" and (
            path == group_root or (path.startswith(group_root + "/") and path.endswith("/children"))
        ):
            body = json.loads(request.content)
            self.writes.append(("POST", path, copy.deepcopy(body)))
            self.group_sequence += 1
            body["id"] = "group-" + str(self.group_sequence)
            body["subGroupCount"] = 0
            self.data.setdefault(path, []).append(body)
            detail = group_root + "/" + body["id"]
            self.data[detail] = body
            self.data[detail + "/children"] = []
            self.data[detail + "/members"] = []
            if path.endswith("/children"):
                self.data[path.removesuffix("/children")]["subGroupCount"] += 1
            return httpx.Response(201)
        if (
            path.startswith(COMPANY + "/users/")
            and "/groups/" in path
            and request.method == "DELETE"
        ):
            user_path, group_id = path.split("/groups/", 1)
            self.writes.append(("DELETE", path, None))
            self.data[user_path + "/groups"] = [
                group
                for group in self.data.get(user_path + "/groups", [])
                if group["id"] != group_id
            ]
            return httpx.Response(204)
        if path.startswith(COMPANY + "/users/") and "/groups/" in path and request.method == "PUT":
            user_path, group_id = path.split("/groups/", 1)
            group = self.data[group_root + "/" + group_id]
            self.writes.append(("PUT", path, None))
            memberships = self.data.setdefault(user_path + "/groups", [])
            if not any(item["id"] == group_id for item in memberships):
                memberships.append(group)
                self.data[group_root + "/" + group_id + "/members"].append(self.data[user_path])
            return httpx.Response(204)
        if (
            request.method == "GET"
            and path.startswith(COMPANY + "/users/")
            and path.endswith("/groups")
        ):
            start = int(request.url.params.get("first", 0))
            end = start + int(request.url.params.get("max", 100))
            return httpx.Response(200, json=self.data.get(path, [])[start:end])
        if path in (COMPANY + "/users", SHARED + "/users"):
            if request.method == "GET":
                users = self.data.get(path, [])
                for key in ("username", "email"):
                    if key in request.url.params:
                        users = [
                            u
                            for u in users
                            if u.get(key, "").casefold() == request.url.params[key].casefold()
                        ]
                start = int(request.url.params.get("first", 0))
                return httpx.Response(
                    200, json=users[start : start + int(request.url.params.get("max", 100))]
                )
            if request.method == "POST":
                body = json.loads(request.content)
                self.writes.append(("POST", path, copy.deepcopy(body)))
                body.pop("credentials")
                body["id"] = "user-" + str(len(self.data.setdefault(path, [])))
                body["username"] = body["username"].lower()
                if body.get("email"):
                    body["email"] = body["email"].lower()
                # Keycloak exposes/stores declared attributes. This catches a
                # missing ownership schema declaration rather than assuming it.
                names = {
                    a["name"]
                    for a in self.data[path.removesuffix("/users") + "/users/profile"]["attributes"]
                }
                body["attributes"] = {k: v for k, v in body["attributes"].items() if k in names}
                if self.drop_owner:
                    body["attributes"].pop(USER_MARKER.key, None)
                self.data[path].append(body)
                self.data[path + "/" + body["id"]] = body
                return httpx.Response(201)
        if "/users/user-" in path and request.method == "PUT":
            body = json.loads(request.content)
            self.writes.append(("PUT", path, body))
            self.data[path].update(body)
            return httpx.Response(204)
        return super().handle(request)


PROVIDER_URL = "https://provider.test"
ORG = "actual-generated-org-id"


BROKER_SECRET = "private-broker-credential-123"
CLIENT = COMPANY + "/clients/broker-id"


class CompanyServer(UserServer):
    def handle(self, request):
        response = super().handle(request)
        path = request.url.path.removeprefix("/auth")
        if request.method == "GET" and path == COMPANY and response.is_success:
            return httpx.Response(200, json={**response.json(), "id": "realm-id"})
        if request.method == "POST" and path == COMPANY + "/clients" and response.is_success:
            self.data[CLIENT + "/client-secret"] = {"value": BROKER_SECRET}
        if (
            request.method == "POST"
            and path == CLIENT + "/protocol-mappers/models"
            and response.is_success
        ):
            for mapper in self.data[path]:
                if mapper["config"].get("usermodel.clientRoleMapping.rolePrefix") == "":
                    mapper["config"].pop("usermodel.clientRoleMapping.rolePrefix")
        return response


ORGANIZATION = {"id": "actual-generated-org-id", "name": "qe-example", "alias": "qe-example"}
IMPORTERS = SHARED + "/identity-provider/instances/qe-example/mappers"


def onboard_organization(server: Server) -> None:
    """The shared-realm organization and IdP CPA creates for the company realm."""
    provider = {
        "alias": "qe-example",
        "providerId": "oidc",
        "enabled": True,
        "config": {"issuer": BASE + "/realms/qe-example", "clientId": "saas-broker"},
    }
    server.data[SHARED + "/organizations"] = [ORGANIZATION]
    server.data[SHARED + "/organizations/" + ORGANIZATION["id"] + "/identity-providers"] = [
        {"alias": "qe-example"}
    ]
    server.data[SHARED + "/identity-provider/instances"] = [provider]
    server.data[SHARED + "/identity-provider/instances/qe-example"] = provider
    server.data[IMPORTERS] = importer_mappers("qe-example", ORGANIZATION)


class ProviderServer:
    def __init__(self):
        self.subscriptions = {}
        self.policies = {}
        self.created = 0
        self.tokens = {}
        self.lose_create_answer = False
        self.requests = []
        self.writes = []
        self.models = [{"id": "opt-125m"}, {"id": "granite-3-8b"}]
        self.drop_owner = False
        self.drop_policy = False
        self.concurrent_edit = False
        self.org_id = ORG
        self.extra_organizations = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer private-provider-token"
        assert request.headers["Connect-Protocol-Version"] == "1"
        assert request.method == "POST"
        service, procedure = request.url.path.removeprefix("/ai_grid.v1.").split("/")
        payload = json.loads(request.content)
        self.requests.append((service, procedure, payload))
        if service == "Tenants" and procedure == "Get":
            return httpx.Response(
                200,
                json={
                    "object": {"id": self.org_id, "metadata": {"name": "qe-example", "version": 1}}
                },
            )
        if service == "Tenants" and procedure == "List":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"id": ORG, "metadata": {"name": "qe-example", "version": 1}},
                        *self.extra_organizations,
                    ]
                },
            )
        if service == "Models" and procedure == "List":
            offset = payload["offset"]
            return httpx.Response(
                200, json={"items": self.models[offset : offset + payload["limit"]]}
            )
        if service == "Subscriptions":
            name = payload.get("id")
            if procedure == "List":
                items = list(self.subscriptions.values())
                offset = payload["offset"]
                return httpx.Response(
                    200, json={"items": copy.deepcopy(items[offset : offset + payload["limit"]])}
                )
            if procedure == "Get":
                if name not in self.subscriptions:
                    return httpx.Response(404, json={"code": "not_found"})
                policy = self.policies.get(name + "-policy")
                return httpx.Response(
                    200,
                    json={
                        "object": self.subscriptions[name],
                        "authPolicies": [policy] if policy else [],
                    },
                )
            self.writes.append((procedure, copy.deepcopy(payload)))
            if procedure == "Create":
                # Like the provider since 2026-11-12: the id is a base name (at most 49
                # characters) that always gets "-" plus a generated 6-character suffix.
                obj = copy.deepcopy(payload["object"])
                base = obj["id"]
                token = payload.get("requestToken", "")
                if token and not re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", token
                ):
                    return httpx.Response(400, json={"code": "invalid_argument"})
                if token in self.tokens and self.tokens[token] in self.subscriptions:
                    return httpx.Response(
                        200, json={"object": self.subscriptions[self.tokens[token]]}
                    )
                if len(base) > 49 or obj["metadata"].get("name", base) != base:
                    return httpx.Response(400, json={"code": "invalid_argument"})
                assert all(
                    "/" not in key
                    or key in ("openshift.io/description", "openshift.io/display-name")
                    for key in obj["metadata"]["annotations"]
                )
                self.created += 1
                name = f"{base}-{self.created:06d}"
                obj["id"] = obj["metadata"]["name"] = name
                if token:
                    self.tokens[token] = name
                obj["metadata"]["version"] = 1
                if self.drop_owner:
                    obj["metadata"]["annotations"].pop(SUBSCRIPTION_MARKER.key, None)
                for ref in obj["spec"]["modelRefs"]:
                    ref["modelId"] = ref["name"]
                    ref["namespace"] = "models-as-a-service"
                self.subscriptions[name] = obj
                if not self.drop_policy:
                    self.policies[name + "-policy"] = {
                        "id": name + "-policy",
                        "modelRefs": [
                            {"name": ref["name"], "namespace": ref["namespace"]}
                            for ref in obj["spec"]["modelRefs"]
                        ],
                        "subjectGroups": [
                            obj["spec"]["organization"]["id"] + "/" + group
                            for group in obj["spec"]["owner"]["groups"]
                        ],
                    }
                if self.lose_create_answer:
                    return httpx.Response(503, json={"code": "unavailable"})
                return httpx.Response(200, json={"object": obj})
            if procedure == "Delete":
                obj = self.subscriptions[name]
                if self.concurrent_edit:
                    obj["metadata"]["version"] += 1
                if payload["resourceVersion"] != obj["metadata"]["version"]:
                    return httpx.Response(
                        409, json={"code": "aborted", "message": "private-server-details"}
                    )
                del self.subscriptions[name]
                self.policies.pop(name + "-policy", None)
                return httpx.Response(200, json={})
        raise AssertionError("Unexpected provider request")


class FakeBrokerSecret(BrokerSecret):
    """In-memory hub Secret store with oc-equivalent read/create/delete semantics."""

    def __init__(self, name: str, store: dict[tuple[str, str], dict[str, Any]], **kwargs):
        super().__init__(name, **kwargs)
        object.__setattr__(self, "store", store)

    def read(self) -> dict[str, Any] | None:
        secret = self.store.get((self.namespace, self.name))
        return copy.deepcopy(secret) if secret else None

    def create(self, value: bytes, owner: Any) -> None:
        if (self.namespace, self.name) in self.store:
            raise AgError("Cluster command failed (already_exists).")
        self.store[(self.namespace, self.name)] = {
            "kind": "Secret",
            "metadata": {
                "name": self.name,
                "namespace": self.namespace,
                "uid": f"uid-{len(self.store) + 1}",
                "resourceVersion": "1",
                "labels": {MANAGED_BY[0]: MANAGED_BY[1]},
                "annotations": owner.annotations(),
            },
            "data": {KEY: base64.b64encode(value).decode()},
        }

    def delete(self, reviewed: dict[str, Any]) -> None:
        current = self.store.get((self.namespace, self.name))
        if current is not None and any(
            current["metadata"].get(k) != reviewed["metadata"].get(k)
            for k in ("uid", "resourceVersion")
        ):
            raise AgError("Cluster command failed (conflict).")
        self.store.pop((self.namespace, self.name), None)
