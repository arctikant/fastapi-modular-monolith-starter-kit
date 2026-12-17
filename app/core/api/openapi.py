from typing import Any

from fastapi import FastAPI
from pydantic.json_schema import models_json_schema

from app.core.api.schemas import PROBLEM_MEDIA_TYPE, ProblemDetail


def _collect_refs(node: Any) -> set[str]:
    """Collect exact OpenAPI `$ref` targets from nested dicts and lists."""
    refs: set[str] = set()
    if isinstance(node, dict):
        ref = node.get('$ref')
        if isinstance(ref, str):
            refs.add(ref)
        for value in node.values():
            refs.update(_collect_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.update(_collect_refs(item))
    return refs


def configure_problem_openapi(app: FastAPI) -> None:
    """Align FastAPI's OpenAPI schema with RFC 9457 `ProblemDetail` error responses."""
    original_openapi = app.openapi

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema

        schema = original_openapi()
        schemas = schema.setdefault('components', {}).setdefault('schemas', {})

        schema_map, top_level_schema = models_json_schema(
            [(ProblemDetail, 'serialization')],
            ref_template='#/components/schemas/{model}',
        )
        for name, def_schema in top_level_schema.get('$defs', {}).items():
            schemas[name] = def_schema

        problem_schema = schema_map[(ProblemDetail, 'serialization')]
        if '$ref' not in problem_schema:
            schemas['ProblemDetail'] = problem_schema

        paths = schema.get('paths', {})
        for path_item in paths.values():
            if not isinstance(path_item, dict):
                continue
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.get('responses')
                if not isinstance(responses, dict):
                    continue
                resp_422 = responses.get('422')
                if not isinstance(resp_422, dict):
                    continue
                content = resp_422.get('content')
                if not isinstance(content, dict):
                    continue
                json_ref = content.get('application/json', {}).get('schema', {}).get('$ref')
                if json_ref == '#/components/schemas/HTTPValidationError':
                    content.pop('application/json', None)
                    content[PROBLEM_MEDIA_TYPE] = {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}

        path_refs = _collect_refs(paths)
        if '#/components/schemas/HTTPValidationError' not in path_refs:
            schemas.pop('HTTPValidationError', None)
        if '#/components/schemas/ValidationError' not in (_collect_refs(schemas) | path_refs):
            schemas.pop('ValidationError', None)

        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
