import asyncio
import json
import pytest
import websockets
from app.services.gptr_client import BackendDisconnected, BackendError, BackendStalled, GPTRClient


@pytest.mark.asyncio
async def test_gptr_client_success():
    async def handler(websocket):
        msg = await websocket.recv()
        assert msg.startswith("start")
        # send log
        await websocket.send(json.dumps({"type": "logs", "output": "Thinking..."}))
        # send path
        await websocket.send(json.dumps({"type": "path", "output": {"md": "outputs/report.md"}}))

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    client = GPTRClient(ws_url=f"ws://127.0.0.1:{port}", idle_timeout_s=5.0, total_timeout_s=10.0)
    paths = await client.run({"task": "test"})
    assert paths == {"md": "outputs/report.md"}

    server.close()
    await server.wait_closed()


@pytest.mark.asyncio
async def test_gptr_client_backend_error():
    async def handler(websocket):
        await websocket.recv()
        await websocket.send(json.dumps({"type": "error", "output": "Model context exceeded"}))

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    client = GPTRClient(ws_url=f"ws://127.0.0.1:{port}", idle_timeout_s=5.0, total_timeout_s=10.0)
    with pytest.raises(BackendError, match="Model context exceeded"):
        await client.run({"task": "test"})

    server.close()
    await server.wait_closed()


@pytest.mark.asyncio
async def test_gptr_client_premature_disconnect():
    async def handler(websocket):
        await websocket.recv()
        await websocket.send(json.dumps({"type": "logs", "output": "Bye"}))
        await websocket.close(1000, "Done")

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    client = GPTRClient(ws_url=f"ws://127.0.0.1:{port}", idle_timeout_s=5.0, total_timeout_s=10.0)
    with pytest.raises(BackendDisconnected):
        await client.run({"task": "test"})

    server.close()
    await server.wait_closed()


@pytest.mark.asyncio
async def test_gptr_client_idle_timeout():
    async def handler(websocket):
        await websocket.recv()
        await asyncio.sleep(2.0)  # server hangs

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    client = GPTRClient(ws_url=f"ws://127.0.0.1:{port}", idle_timeout_s=0.5, total_timeout_s=5.0)
    with pytest.raises(BackendStalled):
        await client.run({"task": "test"})

    server.close()
    await server.wait_closed()
