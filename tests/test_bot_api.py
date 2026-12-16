import asyncio
import json

from aiohttp import web

from reqbot.services.bot_api import BotAPI


def test_upload_sends_the_file_and_fields_as_multipart():
    async def go():
        received = {}

        async def handler(request):
            form = await request.post()
            received["path"] = request.path
            received["fields"] = {k: v for k, v in form.items() if isinstance(v, str)}
            upload = form["document"]
            received["file"] = (upload.filename, upload.file.read())
            return web.json_response({"ok": True, "result": {"message_id": 1}})

        app = web.Application()
        app.router.add_post("/bot1:token/sendDocument", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]

        api = BotAPI("1:token")
        api._base_url = f"http://127.0.0.1:{port}/bot1:token/"
        await api.open()
        try:
            result = await api.upload(
                "sendDocument", "document", "users.json", b'{"users":[]}',
                chat_id=-100123, caption="#UsersBackup", disable_notification=True,
                media={"type": "document"},
            )
        finally:
            await api.close()
            await runner.cleanup()
        return result, received

    result, received = asyncio.run(go())
    assert result == {"ok": True, "result": {"message_id": 1}}
    assert received["file"] == ("users.json", b'{"users":[]}')
    assert received["fields"]["chat_id"] == "-100123"
    assert received["fields"]["caption"] == "#UsersBackup"
    assert received["fields"]["disable_notification"] == "true"
    assert json.loads(received["fields"]["media"]) == {"type": "document"}


def test_upload_reports_a_network_error_without_the_token():
    async def go():
        api = BotAPI("1:secret-token")
        api._base_url = "http://127.0.0.1:9/bot1:secret-token/"
        await api.open()
        try:
            return await api.upload("sendDocument", "document", "users.json", b"{}", chat_id=1)
        finally:
            await api.close()

    result = asyncio.run(go())
    assert result["ok"] is False and result["error_code"] == 0
    assert "secret-token" not in result["description"]
