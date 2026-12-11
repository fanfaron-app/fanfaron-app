import fakeredis
from starlette.requests import Request

from fanfaron.routers.dependencies import get_redis


async def test_requests_share_the_client_opened_at_startup():
    """Each request gets the client the lifespan put in the app's state."""
    redis = fakeredis.aioredis.FakeRedis()
    request = Request({"type": "http", "state": {"redis": redis}})

    assert await get_redis(request) is redis
