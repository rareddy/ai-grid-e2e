"""Sanitized errors with stable machine-readable categories and HTTP metadata."""

from typing import Any


class AgError(Exception):
    """Only sanitized messages belong here; never include raw response bodies."""

    category = "operation_error"

    def as_dict(self) -> dict[str, Any]:
        return {"category": self.category, "message": str(self)}


class ConfigError(AgError):
    category = "configuration_error"

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field

    def as_dict(self) -> dict[str, Any]:
        return {**super().as_dict(), **({"field": self.field} if self.field else {})}


class ValidationError(AgError):
    category = "validation_error"


class ConfirmationError(AgError):
    category = "confirmation_required"


class TransportError(AgError):
    category = "transport_error"


class ContractError(AgError):
    category = "contract_error"


class AuthenticationRequired(AgError):
    category = "authentication_required"


class HttpStatusError(AgError):
    category = "http_error"

    def __init__(
        self,
        message: str,
        *,
        service: str,
        status_code: int,
        product_code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.service = service
        self.status_code = status_code
        self.product_code = product_code
        self.headers = headers or {}

    def as_dict(self) -> dict[str, Any]:
        return {
            **super().as_dict(),
            "service": self.service,
            "status_code": self.status_code,
            "product_code": self.product_code,
            "headers": self.headers,
        }


class NotFoundError(AgError):
    category = "not_found"
