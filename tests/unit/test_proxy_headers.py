import asyncio

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware


def run_middleware(middleware, scope):
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message):
        return None

    asyncio.run(middleware(scope, receive, send))


def test_untrusted_peer_cannot_override_client_or_scheme():
    observed = {}

    async def app(scope, _receive, _send):
        observed["client"] = scope["client"]
        observed["scheme"] = scope["scheme"]

    middleware = ProxyHeadersMiddleware(app, trusted_hosts=["192.0.2.0/24"])
    scope = {
        "type": "http",
        "scheme": "http",
        "client": ("198.51.100.20", 4321),
        "headers": [
            (b"x-forwarded-for", b"203.0.113.8"),
            (b"x-forwarded-proto", b"https"),
        ],
    }

    run_middleware(middleware, scope)

    assert observed == {"client": ("198.51.100.20", 4321), "scheme": "http"}


def test_explicitly_trusted_peer_supplies_forwarded_client_and_scheme():
    observed = {}

    async def app(scope, _receive, _send):
        observed["client"] = scope["client"]
        observed["scheme"] = scope["scheme"]

    middleware = ProxyHeadersMiddleware(app, trusted_hosts=["192.0.2.0/24"])
    scope = {
        "type": "http",
        "scheme": "http",
        "client": ("192.0.2.10", 4321),
        "headers": [
            (b"x-forwarded-for", b"203.0.113.8"),
            (b"x-forwarded-proto", b"https"),
        ],
    }

    run_middleware(middleware, scope)

    assert observed == {"client": ("203.0.113.8", 0), "scheme": "https"}
