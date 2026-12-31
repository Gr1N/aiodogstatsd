import asyncio
from http import HTTPStatus
from typing import AsyncIterator, Awaitable, Callable, Optional, Protocol, cast

from aiohttp import web
from aiohttp.web_urldispatcher import MatchInfoError, PlainResource

from aiodogstatsd import Client, typedefs
from aiodogstatsd.compat import get_event_loop

__all__ = (
    "DEFAULT_CLIENT_APP_KEY",
    "DEAFULT_REQUEST_DURATION_METRIC_NAME",
    "DEFAULT_REQUEST_DURATION_METRIC_NAME",
    "cleanup_context_factory",
    "middleware_factory",
)


DEFAULT_CLIENT_APP_KEY = "statsd"
DEFAULT_REQUEST_DURATION_METRIC_NAME = "http_request_duration"
# Misspelled name is kept for backward compatibility
DEAFULT_REQUEST_DURATION_METRIC_NAME = DEFAULT_REQUEST_DURATION_METRIC_NAME

# There is no standard status code for a request cancelled by a client, and nobody will
# receive it, so use the one that was introduced by nginx.
CLIENT_CLOSED_REQUEST_STATUS = 499


_THandler = Callable[[web.Request], Awaitable[web.StreamResponse]]


class _TMiddleware(Protocol):
    def __call__(
        self, request: web.Request, handler: _THandler
    ) -> Awaitable[web.StreamResponse]: ...


def cleanup_context_factory(
    *,
    client_app_key: str = DEFAULT_CLIENT_APP_KEY,
    host: str = "localhost",
    port: int = 9125,
    namespace: Optional[typedefs.MNamespace] = None,
    constant_tags: Optional[typedefs.MTags] = None,
    read_timeout: float = 0.5,
    close_timeout: Optional[float] = None,
    sample_rate: typedefs.MSampleRate = 1,
    pending_queue_size: int = 2**16,
) -> Callable[[web.Application], AsyncIterator[None]]:
    async def cleanup_context(app: web.Application) -> AsyncIterator[None]:
        app[client_app_key] = Client(
            host=host,
            port=port,
            namespace=namespace,
            constant_tags=constant_tags,
            read_timeout=read_timeout,
            close_timeout=close_timeout,
            sample_rate=sample_rate,
            pending_queue_size=pending_queue_size,
        )
        await app[client_app_key].connect()
        yield
        await app[client_app_key].close()

    return cleanup_context


def middleware_factory(
    *,
    client_app_key: str = DEFAULT_CLIENT_APP_KEY,
    request_duration_metric_name: str = DEFAULT_REQUEST_DURATION_METRIC_NAME,
    collect_not_allowed: bool = False,
    collect_not_found: bool = False,
    collect_cancelled: bool = False,
) -> _TMiddleware:
    @web.middleware
    async def middleware(
        request: web.Request, handler: _THandler
    ) -> web.StreamResponse:
        loop = get_event_loop()
        request_started_at = loop.time()

        # By default response status is 500 because we don't want to write any logic for
        # catching exceptions except exceptions which inherited from
        # `web.HTTPException`. And also we will override response status in case of any
        # successful handler execution.
        response_status = cast(int, HTTPStatus.INTERNAL_SERVER_ERROR.value)
        cancelled = False

        try:
            response = await handler(request)
            response_status = response.status
        except web.HTTPException as e:
            response_status = e.status
            raise e
        except asyncio.CancelledError:
            response_status = CLIENT_CLOSED_REQUEST_STATUS
            cancelled = True
            raise
        finally:
            if (  # pragma: no branch
                not cancelled or collect_cancelled
            ) and _proceed_collecting(
                request, response_status, collect_not_allowed, collect_not_found
            ):
                request_duration = (loop.time() - request_started_at) * 1000
                request.app[client_app_key].timing(
                    request_duration_metric_name,
                    value=request_duration,
                    tags={
                        "method": request.method,
                        "path": _derive_request_path(request),
                        "status": response_status,
                    },
                )

        return response

    return middleware


def _proceed_collecting(
    request: web.Request,
    response_status: int,
    collect_not_allowed: bool,
    collect_not_found: bool,
) -> bool:
    if isinstance(request.match_info, MatchInfoError) and (
        (response_status == HTTPStatus.METHOD_NOT_ALLOWED and not collect_not_allowed)
        or (response_status == HTTPStatus.NOT_FOUND and not collect_not_found)
    ):
        return False

    return True


def _derive_request_path(request: web.Request) -> str:
    # Path sent by a client can be used only if it's the only possible path for a matched
    # resource. For any other resource (dynamic, static, etc.) we need to use canonical
    # path, otherwise clients are able to produce an unlimited number of tag values.
    resource = request.match_info.route.resource
    if resource is None or isinstance(resource, PlainResource):
        return request.path

    # Canonical path is empty for a static resource which is served from the root
    return resource.canonical or "/"
