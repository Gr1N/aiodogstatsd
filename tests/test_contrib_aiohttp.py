import asyncio
import sys
from contextlib import suppress
from http import HTTPStatus

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from yarl import URL

from aiodogstatsd import protocol, typedefs
from aiodogstatsd.contrib import aiohttp as aiodogstatsd

pytestmark = pytest.mark.asyncio


def all_tasks():
    if sys.version_info >= (3, 7):
        return asyncio.all_tasks()
    else:
        tasks = list(asyncio.Task.all_tasks())
        return {t for t in tasks if not t.done()}


def current_task():
    if sys.version_info >= (3, 7):
        return asyncio.current_task()
    else:
        return asyncio.Task.current_task()


@pytest.fixture(autouse=True)
async def aiohttp_server(unused_tcp_port, unused_udp_port, tmp_path):
    async def handler_hello(request):
        return web.json_response({"hello": "aiodogstatsd"})

    async def handler_hello_variable(request):
        return web.json_response({"hello": request.match_info["name"]})

    async def handler_bad_request(request):
        return web.json_response({"hello": "bad"}, status=HTTPStatus.BAD_REQUEST)

    async def handler_internal_server_error(request):
        raise NotImplementedError()

    async def handler_unauthorized(request):
        raise web.HTTPUnauthorized()

    app = web.Application(middlewares=[aiodogstatsd.middleware_factory()])
    app.cleanup_ctx.append(
        aiodogstatsd.cleanup_context_factory(
            host="0.0.0.0",
            port=unused_udp_port,
            constant_tags={"whoami": "batman"},
            read_timeout=0.05,
        )
    )

    app.add_routes(
        [
            web.get("/hello", handler_hello),
            web.get("/hello/{name}", handler_hello_variable),
            web.post("/bad_request", handler_bad_request),
            web.get("/internal_server_error", handler_internal_server_error),
            web.get("/unauthorized", handler_unauthorized),
            web.static("/static", tmp_path),
        ]
    )

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, host="0.0.0.0", port=unused_tcp_port)
    await site.start()
    yield
    await runner.cleanup()


@pytest.fixture
def aiohttp_server_url(unused_tcp_port):
    return URL(f"http://0.0.0.0:{unused_tcp_port}")


@pytest.fixture(autouse=True)
def mock_loop_time(mocker):
    mock_loop = mocker.Mock()
    mock_loop.time.side_effect = [0, 1]

    mocker.patch("aiodogstatsd.contrib.aiohttp.get_event_loop", return_value=mock_loop)


class TestAIOHTTP:
    async def test_ok(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(aiohttp_server_url / "hello") as resp:
                    assert resp.status == HTTPStatus.OK

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/hello,status:200"
        ]

    async def test_ok_variable_route(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(aiohttp_server_url / "hello" / "batman") as resp:
                    assert resp.status == HTTPStatus.OK

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/hello/{name},status:200"
        ]

    @pytest.mark.parametrize(
        "collect_cancelled, expected",
        (
            (False, []),
            (
                True,
                [b"http_request_duration:1000|ms|#method:GET,path:/slow,status:499"],
            ),
        ),
    )
    async def test_cancelled(self, collect_cancelled, expected):
        started = asyncio.Event()

        async def handler_slow(request):
            started.set()
            await asyncio.sleep(10)

        collected = []

        class FakeClient:
            def timing(self, name, *, value, tags):
                collected.append(
                    protocol.build(
                        name=name,
                        namespace=None,
                        value=value,
                        type_=typedefs.MType.TIMING,
                        tags=tags,
                        sample_rate=1,
                    )
                )

        app = web.Application(
            middlewares=[
                aiodogstatsd.middleware_factory(collect_cancelled=collect_cancelled)
            ]
        )
        app[aiodogstatsd.DEFAULT_CLIENT_APP_KEY] = FakeClient()
        app.router.add_get("/slow", handler_slow)

        runner = web.AppRunner(app, handler_cancellation=True)
        await runner.setup()
        await web.TCPSite(runner, host="127.0.0.1", port=0).start()
        host, port = runner.addresses[0]

        # Client closes the connection without waiting for a response
        async with aiohttp.ClientSession() as session:
            request = asyncio.ensure_future(session.get(f"http://{host}:{port}/slow"))
            await started.wait()
            request.cancel()
            with suppress(asyncio.CancelledError):
                await request

        await runner.cleanup()
        assert collected == expected

    async def test_static_route(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        # Path controlled by a client must not be sent, #37
        url = URL(
            f"{aiohttp_server_url}/static/x%0Ainjected.metric:1337|c|%23source:evil",
            encoded=True,
        )

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    assert resp.status == HTTPStatus.NOT_FOUND

            await wait_for(collected)

        # AIOHTTP looks for a file after middlewares, that's why status is 200
        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/static,status:200"
        ]

    async def test_static_route_root(self, tmp_path):
        app = web.Application()
        app.router.add_static("/", tmp_path)

        request = make_mocked_request("GET", "/file.txt")
        request._match_info = await app.router.resolve(request)

        assert aiodogstatsd._derive_request_path(request) == "/"

    async def test_bad_request(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.post(aiohttp_server_url / "bad_request") as resp:
                    assert resp.status == HTTPStatus.BAD_REQUEST

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:POST,path:/bad_request,status:400"
        ]

    async def test_internal_server_error(
        self, aiohttp_server_url, statsd_server, wait_for
    ):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    aiohttp_server_url / "internal_server_error"
                ) as resp:
                    assert resp.status == HTTPStatus.INTERNAL_SERVER_ERROR

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/internal_server_error,status:500"
        ]

    async def test_unauthorized(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(aiohttp_server_url / "unauthorized") as resp:
                    assert resp.status == HTTPStatus.UNAUTHORIZED

            await wait_for(collected)

        assert collected == [
            b"http_request_duration:1000|ms"
            b"|#whoami:batman,method:GET,path:/unauthorized,status:401"
        ]

    async def test_not_allowed(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.post(aiohttp_server_url / "hello") as resp:
                    assert resp.status == HTTPStatus.METHOD_NOT_ALLOWED

            await wait_for(collected)

        assert collected == []

    async def test_not_found(self, aiohttp_server_url, statsd_server, wait_for):
        udp_server, collected = statsd_server

        async with udp_server:
            async with aiohttp.ClientSession() as session:
                async with session.get(aiohttp_server_url / "not_found") as resp:
                    assert resp.status == HTTPStatus.NOT_FOUND

            await wait_for(collected)

        assert collected == []

    @pytest.mark.timeout(10)
    async def test_client_closed_correctly(self):
        # Simulate actual behavior of the web.run_app clean up phase:
        # cancel all active tasks at the end
        # https://git.io/fj56P

        tasks = all_tasks()

        # cancel all tasks except current
        test_task = current_task()
        for task in tasks:
            if task is not test_task:
                task.cancel()

        # should not hang on the end
