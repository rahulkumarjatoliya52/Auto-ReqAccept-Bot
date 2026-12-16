import asyncio
import signal

from aiohttp import web

from reqbot.services.uptime import self_ping, wait_for_stop, watchdog


def test_watchdog_gives_up_after_failures_in_a_row():
    outcomes = iter([None, OSError("down"), None, OSError("down"), OSError("down"), OSError("down")])
    calls = []

    async def check():
        calls.append(1)
        outcome = next(outcomes)
        if outcome:
            raise outcome

    asyncio.run(asyncio.wait_for(watchdog(check, interval=0, timeout=1, max_failures=3), 5))
    assert len(calls) == 6  # the success on the third check reset the count


def test_watchdog_counts_a_hanging_check_as_a_failure():
    async def check():
        await asyncio.sleep(10)

    asyncio.run(asyncio.wait_for(watchdog(check, interval=0, timeout=0.01, max_failures=2), 5))


async def start_server(hits, status=200):
    async def health(request):
        hits.append(request.path)
        return web.json_response({"status": "ok"}, status=status)

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return runner, f"http://127.0.0.1:{runner.addresses[0][1]}/health"


async def ping_until(url, condition):
    task = asyncio.create_task(self_ping(url, interval=0.01))
    try:
        while not condition():
            assert not task.done(), "self_ping stopped"
            await asyncio.sleep(0.01)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_self_ping_keeps_requesting_the_url():
    async def go():
        hits = []
        runner, url = await start_server(hits)
        try:
            await asyncio.wait_for(ping_until(url, lambda: len(hits) >= 3), 5)
        finally:
            await runner.cleanup()
        return hits

    assert asyncio.run(go())[:3] == ["/health"] * 3


def test_self_ping_survives_error_responses():
    async def go():
        hits = []
        runner, url = await start_server(hits, status=503)
        try:
            await asyncio.wait_for(ping_until(url, lambda: len(hits) >= 2), 5)
        finally:
            await runner.cleanup()

    asyncio.run(go())


def test_self_ping_survives_an_unreachable_url():
    async def go():
        deadline = asyncio.get_running_loop().time() + 0.3
        loop = asyncio.get_running_loop()
        await asyncio.wait_for(ping_until("http://127.0.0.1:9/health", lambda: loop.time() > deadline), 5)

    asyncio.run(go())


def test_wait_for_stop_reports_a_failed_health_check():
    async def gives_up():
        return None

    assert asyncio.run(asyncio.wait_for(wait_for_stop(gives_up()), 5)) is False


def test_wait_for_stop_returns_true_on_a_stop_signal():
    async def go():
        async def never():
            await asyncio.Event().wait()

        async def press_ctrl_c():
            await asyncio.sleep(0.1)
            signal.raise_signal(signal.SIGINT)

        sender = asyncio.create_task(press_ctrl_c())
        stopped = await wait_for_stop(never())
        await sender
        return stopped

    assert asyncio.run(asyncio.wait_for(go(), 5)) is True
