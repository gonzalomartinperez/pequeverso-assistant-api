"""Publish `application/problem+json` beside the v1 error envelope in the OpenAPI document.

Clients opt in with an explicit `Accept: application/problem+json` (ADR-0013, contract 1.8).
Rendering lives in `app.presentation.middleware`; this module only describes it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.presentation.middleware import PROBLEM_MEDIA_TYPE
from app.presentation.schemas import ProblemOut

if TYPE_CHECKING:
    from fastapi import FastAPI

_ERROR_REF = "#/components/schemas/ErrorOut"
_PROBLEM_REF = "#/components/schemas/ProblemOut"
_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})


def with_problem_media(spec: dict[str, Any]) -> dict[str, Any]:
    """Add the problem+json media type to every error response that declares ErrorOut."""
    for item in spec.get("paths", {}).values():
        for method in item.keys() & _HTTP_METHODS:
            for status, response in item[method].get("responses", {}).items():
                content = response.get("content", {})
                json_schema = content.get("application/json", {}).get("schema", {})
                if status[:1] in "45" and json_schema.get("$ref") == _ERROR_REF:
                    content[PROBLEM_MEDIA_TYPE] = {"schema": {"$ref": _PROBLEM_REF}}
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    schemas["ProblemOut"] = ProblemOut.model_json_schema(
        ref_template="#/components/schemas/{model}"
    )
    return spec


def install_problem_openapi(app: FastAPI) -> None:
    """Replace the cached OpenAPI builder with one that also describes problem details."""
    original = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = with_problem_media(original())
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
