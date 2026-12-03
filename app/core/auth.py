"""Client authentication and tenant binding."""

from __future__ import annotations

import secrets

from fastapi import Request

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.schemas.gateway import GatewayRequestOptions, RequestHeaders


def authorize(
    request: Request, settings: Settings, options: GatewayRequestOptions
) -> GatewayRequestOptions:
    if not settings.auth_enabled:
        return options
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not supplied:
        raise AuthenticationError("Invalid gateway API key.")
    matched_tenant: str | None = None
    for tenant, keys in settings.tenant_keys.items():
        for key in keys:
            if secrets.compare_digest(supplied.encode(), key.encode()):
                matched_tenant = tenant
    for key in settings.api_keys:
        if secrets.compare_digest(supplied.encode(), key.encode()):
            matched_tenant = settings.default_tenant_id
    if matched_tenant is None:
        raise AuthenticationError("Invalid gateway API key.")
    if RequestHeaders.TENANT_ID in request.headers and options.tenant_id != matched_tenant:
        raise AuthenticationError("API key is not authorized for this tenant.")
    return options.model_copy(update={"tenant_id": matched_tenant})
