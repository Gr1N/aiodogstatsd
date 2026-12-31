import asyncio
from contextlib import asynccontextmanager
from http import HTTPStatus

import pytest
from async_asgi_testclient import TestClient
from fastapi import APIRouter, FastAPI
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Host, Mount, Route, Router
from starlette.staticfiles import StaticFiles

import aiodogstatsd
from aiodogstatsd.contrib.starlette import StatsDMiddleware

pytestmark = pytest.mark.asyncio


class DenyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (b"x-deny", b"1") in scope.get("headers", []):
            response = PlainTextResponse("denied", status_code=HTTPStatus.FORBIDDEN)
            await response(scope, receive, send)
        else:
            await self.app(scope, receive, send)


@pytest.fixture
def starlette_application(unused_udp_port, tmp_path):
    async def handler_hello(request):
        return JSONResponse({"hello": "aiodogstatsd"})

    async def handler_hello_variable(request):
        return JSONResponse({"hello": request.path_params["name"]})

    async def handler_bad_request(request):
        return JSONResponse({"hello": "bad"}, status_code=HTTPStatus.BAD_REQUEST)

    async def handler_internal_server_error(request):
        raise NotImplementedError()

    async def handler_unauthorized(request):
        raise HTTPException(HTTPStatus.UNAUTHORIZED)

    client = aiodogstatsd.Client(
        host="0.0.0.0",
        port=unused_udp_port,
        constant_tags={"whoami": "batman"},
        read_timeout=0.05,
    )

    @asynccontextmanager
    async def lifespan(app):
        async with client:
            yield

    return Starlette(
        debug=True,
        routes=[
            Route("/hello", handler_hello),
            Route("/hello/{name}", handler_hello_variable),
            Route("/bad_request", handler_bad_request, methods=["POST"]),
            Route("/internal_server_error", handler_internal_server_error),
            Route("/unauthorized", handler_unauthorized),
            Route("/partial/{name}", handler_hello_variable, methods=["GET"]),
            Route("/partial/full", handler_hello, methods=["POST"]),
            Mount("/static", StaticFiles(directory=tmp_path)),
            Mount(
                "/api",
                routes=[
                    Mount("/v1", routes=[Route("/{name}", handler_hello_variable)])
                ],
            ),
            Host(
                "batman.local", Router([Route("/host/{name}", handler_hello_variable)])
            ),
        ],
        middleware=[
            Middleware(StatsDMiddleware, client=client),
            Middleware(DenyMiddleware),
        ],
        lifespan=lifespan,
    )


@pytest.fixture(autouse=True)
def mock_loop_time(mocker):
    mock_loop = mocker.Mock()
    mock_loop.time.side_effect = [0, 1]

    mocker.patch(
        "aiodogstatsd.contrib.starlette.get_event_loop", return_value=mock_loop
    )


class TestStarlette:
    async def test_ok(self, starlette_application, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.get("/hello")
                assert resp.status_code == HTTPStatus.OK

                await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/hello,status:200"
        ]

    async def test_ok_variable_route(
        self, starlette_application, statsd_server, wait_for
    ):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.get("/hello/batman")
                assert resp.status_code == HTTPStatus.OK

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/hello/{name},status:200"
        ]

    async def test_bad_request(self, starlette_application, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.post("/bad_request")
                assert resp.status_code == HTTPStatus.BAD_REQUEST

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:POST,path:/bad_request,status:400"
        ]

    async def test_internal_server_error(
        self, starlette_application, statsd_server, wait_for
    ):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                # Here we can't check proper response status code due to realization of
                # test client.
                with pytest.raises(NotImplementedError):
                    await client.get("/internal_server_error")

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/internal_server_error,status:500"
        ]

    async def test_unauthorized(self, starlette_application, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.get("/unauthorized")
                assert resp.status_code == HTTPStatus.UNAUTHORIZED

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/unauthorized,status:401"
        ]

    async def test_not_allowed(self, starlette_application, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.post("/hello")
                assert resp.status_code == HTTPStatus.METHOD_NOT_ALLOWED

            await wait_for(collected)

        assert collected == []

    async def test_not_found(self, starlette_application, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.get("/not_found")
                assert resp.status_code == HTTPStatus.NOT_FOUND

            await wait_for(collected)

        assert collected == []

    @pytest.mark.parametrize(
        "method, path, headers, status, expected_path",
        (
            # Mounted routes
            ("GET", "/api/v1/batman", {}, HTTPStatus.OK, "/api/v1/{name}"),
            ("GET", "/static/file.txt", {}, HTTPStatus.OK, "/static"),
            # Routes without a path
            (
                "GET",
                "/host/batman",
                {"Host": "batman.local"},
                HTTPStatus.OK,
                "/host/{name}",
            ),
            # Full match has a priority over partial one
            ("POST", "/partial/full", {}, HTTPStatus.OK, "/partial/full"),
            # Response is sent before a request reaches the router
            (
                "GET",
                "/hello/batman",
                {"X-Deny": "1"},
                HTTPStatus.FORBIDDEN,
                "/hello/{name}",
            ),
            # There is no route, so special characters must be escaped, #37
            (
                "GET",
                "/x\ninjected:1|c|#a:b,c",
                {"X-Deny": "1"},
                HTTPStatus.FORBIDDEN,
                "/x_injected:1_c__a:b_c",
            ),
        ),
    )
    async def test_path(
        self,
        starlette_application,
        statsd_server,
        wait_for,
        tmp_path,
        method,
        path,
        headers,
        status,
        expected_path,
    ):
        (tmp_path / "file.txt").write_text("hello")
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.open(path, method=method, headers=headers)
                assert resp.status_code == status

            await wait_for(collected)

        assert collected == [
            f"http_request_duration:1000|ms"
            f"|#whoami:batman,method:{method},path:{expected_path},status:{status:d}".encode()
        ]

    @pytest.mark.parametrize("path", ("/static/not_found", "/api/v1/not/found"))
    async def test_not_found_mounted(
        self, starlette_application, statsd_server, wait_for, path
    ):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(starlette_application) as client:
                resp = await client.get(path)
                assert resp.status_code == HTTPStatus.NOT_FOUND

            await wait_for(collected)

        assert collected == []

    @pytest.mark.parametrize(
        "collect_cancelled, expected",
        ((False, []), (True, [{"method": "GET", "path": "/slow", "status": 499}])),
    )
    async def test_cancelled(self, mocker, collect_cancelled, expected):
        started = asyncio.Event()

        async def handler_slow(request):
            started.set()
            await asyncio.sleep(10)

        client = mocker.Mock()
        app = Starlette(
            routes=[Route("/slow", handler_slow)],
            middleware=[
                Middleware(
                    StatsDMiddleware, client=client, collect_cancelled=collect_cancelled
                )
            ],
        )

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/slow",
            "query_string": b"",
            "headers": [],
        }
        request = asyncio.ensure_future(app(scope, asyncio.Event().wait, mocker.Mock()))
        await started.wait()
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request

        assert [c.kwargs["tags"] for c in client.timing.call_args_list] == expected


class TestFastAPI:
    @pytest.fixture
    def fastapi_application(self, unused_udp_port):
        client = aiodogstatsd.Client(
            host="0.0.0.0", port=unused_udp_port, read_timeout=0.05
        )

        @asynccontextmanager
        async def lifespan(app):
            async with client:
                yield

        router = APIRouter(prefix="/users")

        @router.get("/{name}")
        async def handler_user(name: str):
            return {"hello": name}

        nested_router = APIRouter(prefix="/v1")
        nested_router.include_router(router)

        mounted_app = FastAPI()
        mounted_app.include_router(router)

        app = FastAPI(lifespan=lifespan)
        app.add_middleware(StatsDMiddleware, client=client)
        app.include_router(router)
        app.include_router(nested_router, prefix="/api")
        app.mount("/mounted", mounted_app)

        return app

    @pytest.mark.parametrize(
        "path, expected_path",
        (
            ("/users/batman", "/users/{name}"),
            ("/api/v1/users/batman", "/api/v1/users/{name}"),
            ("/mounted/users/batman", "/mounted/users/{name}"),
        ),
    )
    async def test_included_router(
        self, fastapi_application, statsd_server, wait_for, path, expected_path
    ):
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(fastapi_application) as client:
                resp = await client.get(path)
                assert resp.status_code == HTTPStatus.OK

            await wait_for(collected)

        assert collected == [
            f"http_request_duration:1000|ms"
            f"|#method:GET,path:{expected_path},status:200".encode()
        ]

    async def test_included_router_unsupported(
        self, fastapi_application, statsd_server, wait_for, mocker
    ):
        mocker.patch.dict("sys.modules", {"fastapi.routing": None})
        udp_server, collected = statsd_server

        async with udp_server:
            async with TestClient(fastapi_application) as client:
                resp = await client.get("/users/batman")
                assert resp.status_code == HTTPStatus.OK

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms|#method:GET,path:/users/batman,status:200"
        ]
