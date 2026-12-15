"""Uniform, sanitized error envelope: {"code", "message", "details"?}."""

import logging

from rest_framework import status
from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

from routing.services.tomtom import ProviderConfigError, ProviderError

logger = logging.getLogger(__name__)

PROVIDER_STATUS = {
    "no_route": status.HTTP_422_UNPROCESSABLE_ENTITY,
    "provider_timeout": status.HTTP_504_GATEWAY_TIMEOUT,
    "provider_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    "provider_rate_limited": status.HTTP_503_SERVICE_UNAVAILABLE,
    "provider_budget_exhausted": status.HTTP_503_SERVICE_UNAVAILABLE,
    "live_disabled": status.HTTP_503_SERVICE_UNAVAILABLE,
    "provider_auth_failed": status.HTTP_502_BAD_GATEWAY,
    "provider_rejected_request": status.HTTP_502_BAD_GATEWAY,
    "provider_invalid_response": status.HTTP_502_BAD_GATEWAY,
}


def error_response(code: str, message: str, http_status: int, details=None, headers=None):
    body = {"code": code, "message": message}
    if details:
        body["details"] = details
    return Response(body, status=http_status, headers=headers)


def api_exception_handler(exc, context):
    if isinstance(exc, ProviderError):
        headers = None
        if exc.retry_after_s is not None:
            headers = {"Retry-After": str(int(exc.retry_after_s + 0.999))}
        http_status = PROVIDER_STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY)
        return error_response(exc.code, str(exc), http_status, headers=headers)
    if isinstance(exc, ProviderConfigError):
        logger.error("provider configuration error: %s", exc)
        return error_response("config_error", "The server is not configured for routing.", 500)
    if isinstance(exc, Throttled):
        return error_response(
            "rate_limited",
            "Too many requests. Please wait before trying again.",
            status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(exc.wait or 1))},
        )
    if isinstance(exc, ValidationError):
        return error_response(
            "validation_error", "The request is invalid.", status.HTTP_400_BAD_REQUEST, exc.detail
        )
    response = exception_handler(exc, context)
    if response is not None:
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        response.data = {
            "code": getattr(detail, "code", "error"),
            "message": str(detail or "Error"),
        }
        return response
    logger.exception("unhandled API error")
    return error_response("internal_error", "An unexpected error occurred.", 500)
