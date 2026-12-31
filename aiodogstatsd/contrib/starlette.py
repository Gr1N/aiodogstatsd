import asyncio
import sys
from http import HTTPStatus
from typing import Awaitable, Callable, Iterable, Optional, Tuple, cast

from starlette.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute, Match as RouteMatch
from starlette.types import ASGIApp, Scope

from aiodogstatsd import Client
from aiodogstatsd.compat import get_event_loop

__all__ = (
    "DEAFULT_REQUEST_DURATION_METRIC_NAME",
    "DEFAULT_REQUEST_DURATION_METRIC_NAME",
    "StatsDMiddleware",
)


DEFAULT_REQUEST_DURATION_METRIC_NAME = "http_request_duration"
# Misspelled name is kept for backward compatibility
DEAFULT_REQUEST_DURATION_METRIC_NAME = DEFAULT_REQUEST_DURATION_METRIC_NAME

# There is no standard status code for a request cancelled by a client, and nobody will
# receive it, so use the one that was introduced by nginx.
CLIENT_CLOSED_REQUEST_STATUS = 499


class StatsDMiddleware(BaseHTTPMiddleware):
    __slots__ = (
        "_client",
        "_request_duration_metric_name",
        "_collect_not_allowed",
        "_collect_not_found",
        "_collect_cancelled",
    )

    def __init__(
        self,
        app: ASGIApp,
        *,
        client: Client,
        request_duration_metric_name: str = DEFAULT_REQUEST_DURATION_METRIC_NAME,
        collect_not_allowed: bool = False,
        collect_not_found: bool = False,
        collect_cancelled: bool = False,
    ) -> None:
        super().__init__(app)

        self._client = client
        self._request_duration_metric_name = request_duration_metric_name
        self._collect_not_allowed = collect_not_allowed
        self._collect_not_found = collect_not_found
        self._collect_cancelled = collect_cancelled

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        loop = get_event_loop()
        request_started_at = loop.time()

        # Routing modifies the scope in place, but to find a route we need original one.
        request_scope = dict(request.scope)

        # By default response status is 500 because we don't want to write any logic for
        # catching exceptions except exceptions which inherited from `HTTPException`.
        # And also we will override response status in case of any successful handler
        # execution.
        response_status = cast(int, HTTPStatus.INTERNAL_SERVER_ERROR.value)
        cancelled = False

        try:
            response = await call_next(request)
            response_status = response.status_code
        except HTTPException as e:  # pragma: no cover
            # We kept exception handling here (just in case), but code looks useless.
            # We're unable to cover that part of code with tests because the framework
            # handles exceptions somehow different, somehow deeply inside.
            response_status = e.status_code
            raise e
        except asyncio.CancelledError:
            response_status = CLIENT_CLOSED_REQUEST_STATUS
            cancelled = True
            raise
        finally:
            request_path_template, route_found = _derive_request_path_template(
                request, request_scope
            )
            if (not cancelled or self._collect_cancelled) and _proceed_collecting(
                route_found,
                response_status,
                self._collect_not_allowed,
                self._collect_not_found,
            ):
                request_duration = (loop.time() - request_started_at) * 1000
                self._client.timing(
                    self._request_duration_metric_name,
                    value=request_duration,
                    tags={
                        "method": request.method,
                        "path": request_path_template or request_scope["path"],
                        "status": response_status,
                    },
                )

        return response


def _proceed_collecting(
    route_found: bool,
    response_status: int,
    collect_not_allowed: bool,
    collect_not_found: bool,
) -> bool:
    if (
        not route_found
        and response_status == HTTPStatus.NOT_FOUND
        and not collect_not_found
    ):
        return False
    elif response_status == HTTPStatus.METHOD_NOT_ALLOWED and not collect_not_allowed:
        return False

    return True


def _derive_request_path_template(
    request: Request, request_scope: Scope
) -> Tuple[Optional[str], bool]:
    # We need somehow understand request path in templated view this needed in case of
    # parametrized routes. Current realization is not very efficient, but for now, there
    # is no better way to do such things.
    #
    # Router puts itself into the scope, but it can be not reached in case if one of the
    # next middlewares sends a response by itself, that's why we need a fallback.
    router = request.scope.get("router") or getattr(
        request_scope.get("app"), "router", None
    )

    return _match_routes(getattr(router, "routes", ()), request_scope)


def _match_routes(
    routes: Iterable[BaseRoute], scope: Scope
) -> Tuple[Optional[str], bool]:
    # Follow the logic of the framework: the first full match wins, otherwise the first
    # partial match (e.g. method is not allowed) does.
    partial: Optional[Tuple[BaseRoute, Scope]] = None
    for route in routes:
        match, child_scope = route.matches(scope)
        if match == RouteMatch.FULL:
            return _build_path_template(route, {**scope, **child_scope})
        elif match == RouteMatch.PARTIAL and partial is None:
            partial = route, {**scope, **child_scope}

    if partial is not None:
        return _build_path_template(*partial)

    return None, False


def _build_path_template(route: BaseRoute, scope: Scope) -> Tuple[Optional[str], bool]:
    path = getattr(route, "path", None)

    # `Mount` and `Host` only delegate requests to other routes or applications
    routes = getattr(route, "routes", None)
    if routes is None:
        if path is None:
            return _match_fastapi_routes(route, scope)

        return path, True

    # `Host` has no path at all
    path = path or ""
    if not routes:
        # Mounted application is a black box, e.g. static files, so we don't know if the
        # application found something or not.
        return path or "/", False

    child_path, route_found = _match_routes(routes, scope)
    if child_path is None:
        return None, False

    return f"{path}{child_path}", route_found


def _match_fastapi_routes(route: BaseRoute, scope: Scope) -> Tuple[Optional[str], bool]:
    # Since 0.137 FastAPI wraps routers passed to `include_router` with an object which
    # does not have any path, and provides a function to get actual routes. There is no
    # need to import FastAPI: if it's not imported yet then it's not in use.
    iter_route_contexts = getattr(
        sys.modules.get("fastapi.routing"), "iter_route_contexts", None
    )
    if iter_route_contexts is None:
        return None, True

    path, _ = _match_routes(iter_route_contexts([route]), scope)
    return path, True
