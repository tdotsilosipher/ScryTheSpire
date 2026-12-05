import json
import os
from aiokafka import AIOKafkaProducer

DEFAULT_BOOTSTRAP = "localhost:9092"
DEFAULT_TOPIC = "spire.runs.logged"


class RunEventProducer:
    def __init__(
        self,
        bootstrap_servers: str | None = None,
        topic: str | None = None,
    ) -> None:
        self.bootstrap_servers = (
            bootstrap_servers
            or os.getenv("KAFKA_BOOTSTRAP_SERVERS", DEFAULT_BOOTSTRAP)
        )
        self.topic = topic or os.getenv("RUN_TOPIC", DEFAULT_TOPIC)
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        if self._producer is None:
            self._producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            )
            await self._producer.start()

    async def stop(self) -> None:
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    async def publish_run(self, seed: str, run_data: dict) -> None:
        if self._producer is None:
            await self.start()
        payload = {
            "seed": str(seed),
            "run_data": run_data,
        }
        await self._producer.send_and_wait(
            self.topic,
            key=str(seed),
            value=payload,
        )