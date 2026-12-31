# Starlette

`aiodogstatsd` library can be easily used with [`Starlette`](https://www.starlette.io) web framework by using client and middleware provided.

At first you need to install `aiodogstatsd` with required extras:

```sh
pip install aiodogstatsd[starlette]
```

Then you can use code below as is to get initialized client and middleware:

```python
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.middleware import Middleware

import aiodogstatsd
from aiodogstatsd.contrib.starlette import StatsDMiddleware


client = aiodogstatsd.Client()


@asynccontextmanager
async def lifespan(app):
    async with client:
        yield


app = Starlette(
    middleware=[Middleware(StatsDMiddleware, client=client)],
    lifespan=lifespan,
)
```

The same middleware can be used with [`FastAPI`](https://fastapi.tiangolo.com).

Optionally you can provide additional configuration to the middleware:

- `request_duration_metric_name` — name of request duration metric  (default: `http_request_duration`);
- `collect_not_allowed` — collect or not `405 Method Not Allowed` responses;
- `collect_not_found` — collect or not `404 Not Found` responses;
- `collect_cancelled` — collect or not requests cancelled before a response was sent, e.g. because a client closed the connection. Such requests are collected with `499` status.
