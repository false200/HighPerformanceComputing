import asyncio
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lattice.coordinator.server import Coordinator
from lattice.protocol.messages import MessageType, decode, encode, make
from lattice.worker.agent import WorkerAgent
from lattice.worker.consent import ResourceOffer


async def rpc(host, port, msg):
    reader, writer = await asyncio.open_connection(host, port)
    try:
        writer.write(encode(msg))
        await writer.drain()
        line = await reader.readline()
        return decode(line)
    finally:
        writer.close()
        await writer.wait_closed()


def test_heat_job_roundtrip(tmp_path):
    async def _run():
        cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text(encoding="utf-8"))
        cfg["auth"]["require_token"] = False
        cfg["storage"]["backend"] = "local"
        cfg["storage"]["local_root"] = str(tmp_path)
        cfg["cloudwatch"]["enabled"] = False
        cfg["bedrock"]["enabled"] = False
        cfg["master"]["port"] = 19100
        coord = Coordinator(cfg)
        await coord.start()

        offer = ResourceOffer(cores=2, memory_mb=2048, gpus=0, max_cores=2, max_memory_mb=2048)
        worker = WorkerAgent(
            master="127.0.0.1:19100",
            kind="campus",
            name="test",
            token="",
            offer=offer,
            account_username="",
        )
        wtask = asyncio.create_task(worker.run())
        await asyncio.sleep(0.6)

        sub = await rpc(
            "127.0.0.1",
            19100,
            make(MessageType.JOB_SUBMIT, kernel="heat2d", policy="campus_only", chunks=2, deadline_sec=60),
        )
        assert sub and sub.get("ok"), sub
        job_id = sub["job_id"]

        finished = False
        for _ in range(50):
            st = await rpc("127.0.0.1", 19100, make(MessageType.JOB_STATUS, job_id=job_id))
            if st and st.get("finished"):
                finished = True
                assert st.get("done") == st.get("total")
                break
            await asyncio.sleep(0.2)

        wtask.cancel()
        try:
            await wtask
        except asyncio.CancelledError:
            pass
        await coord.stop()
        assert finished

    asyncio.run(_run())
