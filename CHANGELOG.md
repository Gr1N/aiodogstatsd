# Changelog for aiodogstatsd

## 0.18.0 (20XX-XX-XX)

## 0.17.0 (2026-12-31)

- **Security:** Fixed metrics injection. Special characters in names, tags and values of metrics are replaced with `_`, before that anyone who is able to send HTTP requests to a service with `AIOHTTP` or `Starlette` middleware was able to send arbitrary metrics, #37 by @r3vpwnx
- **Breaking Change:** Dropped Python 3.7.*, 3.8.* and 3.9.* support
- **Breaking Change:** `AIOHTTP` middleware sends a prefix of a static route (e.g. `/static`) as a `path` tag instead of a path to a file, #37
- **Breaking Change:** `Starlette` middleware sends a full path template of a mounted route (e.g. `/api/users/{id}`) as a `path` tag instead of a requested path, #37
- **Breaking Change:** `AIOHTTP` and `Starlette` middlewares do not send metrics for cancelled requests, before that they were sent with `500` status. Can be enabled by passing `collect_cancelled` named argument, in that case `499` status is used, #34
- **Breaking Change:** `.timeit()` and `.timeit_task()` send fractions of milliseconds, before that values were rounded down, #36
- Added Python 3.11.*, 3.12.*, 3.13.*, 3.14.* and 3.15.* support
- Added `.set()`, #33 by @danrobinson88
- Added `pending_queue_size` to `AIOHTTP` cleanup context factory
- Added `DEFAULT_REQUEST_DURATION_METRIC_NAME`, misspelled `DEAFULT_REQUEST_DURATION_METRIC_NAME` is still available
- Fixed `.timeit()` used as a decorator for coroutine functions, before that it always sent `0`, #36
- Fixed `Starlette` middleware failures: `FastAPI` >= 0.137 included routers, `Host` routes and responses sent by other middlewares
- Fixed `Starlette` middleware to follow the framework in case of several routes matching the same path
- Fixed `.close()` of a client which is not connected
- Fixed `sample_rate=0`, before that all metrics were sent

## 0.16.0 (2021-12-12)

- Added Python 3.10.* support
- Dropped Sanic support
- Fixed AIOHTTP support, #30

## 0.15.0 (2020-12-21)

- Added `.timeit_task()`, `asyncio.create_task` like function that sends timing metric when the task finishes, #29 by @aviramha
- Added `threshold_ms` (Optional) to `.timeit()` for sending timing metric only when exceeds threshold, #27 by @aviramha

## 0.14.0 (2020-11-16)

- Added Python 3.9.* support
- Fixed `.timeit()` in case of unhandled exceptions, #26

## 0.13.0 (2020-07-29)

- Added configuration option to limit pending queue size. Can be configured by passing `pending_queue_size` named argument into `aiodogstatsd.Client` class. By default: `65536`, #24

## 0.12.0 (2020-05-29)

- Added `connected`, `closing` and `disconnected` client properties. Can be used to check connection state of client, #23
- Bumped minimum required `Sanic` version, #23

## 0.11.0 (2020-02-21)

- Updated documentation: described why 9125 port used by default, #16
- Added [`Starlette`](https://www.starlette.io) framework integration helpers (middleware), #15
- Fixed futures initialization. From this time futures always initialized in the same event loop, #15
- Added [documentation](https://gr1n.github.io/aiodogstatsd), #18

## 0.10.0 (2019-12-03)

- Fixed `MTags` type to be a `Mapping` to avoid common invariance type-checking errors, #14 by @JayH5

## 0.9.0 (2019-11-29)

- Added sample rate as class attribute, for setting sample rate class-wide, #11 by @aviramha
- Added timer context manager for easily timing events, #12 by @aviramha
- Added Python 3.8.* support, #7

## 0.8.0 (2019-11-03)

- Fixed `AIOHTTP` middleware to catch any possible exception, #6
- Fixed `AIOHTTP` middleware to properly handle variable routes, #8

## 0.7.0 (2019-08-14)

- Fixed `AIOHTTP` graceful shutdown, #5 by @Reskov

## 0.6.0 (2019-05-24)

- **Breaking Change:** Send time in milliseconds in middlewares, #3 by @eserge

## 0.5.0 (2019-05-16)

- Added [`AIOHTTP`](https://aiohttp.readthedocs.io/) framework integration helpers (cleanup context and middleware).
- Added [`Sanic`](https://sanicframework.org/) framework integration helpers (listeners and middlewares).

## 0.4.0 (2019-04-29)

- Added Python 3.6.* support.

## 0.3.0 (2019-04-21)

- Fixed datagram format.

## 0.2.0 (2019-04-06)

- Added possibility to use `aiodogstatsd.Client` as a context manager.

## 0.1.0 (2019-02-10)

- Initial release.
