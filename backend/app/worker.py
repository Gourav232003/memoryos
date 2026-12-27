"""RQ worker entry point: python -m app.worker"""

from __future__ import annotations

import redis
from rq import Queue, SimpleWorker

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.jobs import QUEUE, recover
from memoryos_ml.models import get_models


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.is_production)
    log = get_logger("worker")
    connection = redis.Redis.from_url(settings.redis_url)
    get_models().warm_up()
    queue = Queue(QUEUE, connection=connection)
    # Only the first worker to start may requeue: others would steal work in progress.
    if (
        connection.set("memoryos:recovering", "1", nx=True, ex=60)
        and not queue.started_job_registry
    ):
        queue.empty()
        log.info("recovered", documents=recover())
    # SimpleWorker does not fork, so the loaded models stay warm between jobs.
    SimpleWorker([queue], connection=connection).work()


if __name__ == "__main__":
    main()
