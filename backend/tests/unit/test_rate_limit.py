from app.core.rate_limit import InMemoryRateLimiter


async def test_allows_up_to_limit_then_blocks() -> None:
    limiter = InMemoryRateLimiter()
    results = [await limiter.hit("k", limit=3, window_seconds=60) for _ in range(4)]
    assert [r.allowed for r in results] == [True, True, True, False]
    assert 1 <= results[-1].retry_after_seconds <= 60


async def test_keys_are_independent_and_reset_clears() -> None:
    limiter = InMemoryRateLimiter()
    assert (await limiter.hit("a", 1, 60)).allowed
    assert not (await limiter.hit("a", 1, 60)).allowed
    assert (await limiter.hit("b", 1, 60)).allowed
    await limiter.reset()
    assert (await limiter.hit("a", 1, 60)).allowed
