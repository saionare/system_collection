
import argparse
import logging
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request

from app.api.routes import router
from app.core import CollectionSystem

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "system.log"


class ConsoleLogFilter(logging.Filter):
    def filter(self, record):
        return not (
            record.name == "system_collection.processor"
            and record.levelno >= logging.WARNING
        )


def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
        handler.close()

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(ConsoleLogFilter())

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)


def create_app(system: CollectionSystem):
    application = FastAPI(
        title="System Collection API",
        description="Система сбора, проверки и хранения телеметрии",
        version="2.0.0",
    )

    @application.get("/")
    async def root():
        return {
            "name": "System Collection",
            "status": "running",
            "docs": "/docs",
            "description": "Система сбора, проверки и хранения телеметрии"
        }

    application.state.system = system

    @application.middleware("http")
    async def attach_system(request: Request, call_next):
        request.state.system = system
        return await call_next(request)

    application.include_router(router)
    return application


def main():
    parser = argparse.ArgumentParser(description="System Collection")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--retention-seconds", type=float, default=None)
    parser.add_argument("--load-test", action="store_true")
    parser.add_argument("--seconds", type=int, default=10)

    args = parser.parse_args()

    setup_logging()

    logger = logging.getLogger("system_collection")

    logger.info("Запуск системы сбора телеметрии")
    logger.info("Файл журнала: %s", LOG_FILE)

    system = CollectionSystem(ROOT, args.retention_seconds)

    if args.load_test:
        deadline = time.monotonic() + max(1, args.seconds)
        next_tick = time.monotonic()

        while time.monotonic() < deadline:
            result = system.collect_snapshot()

            print(
                f"Получено: {result['received']}; "
                f"валидно: {result['valid']}; "
                f"отклонено: {result['invalid']}; "
                f"время цикла: {result['duration_ms']} мс"
            )

            next_tick += 1.0
            delay = next_tick - time.monotonic()

            if delay > 0:
                time.sleep(delay)
            else:
                next_tick = time.monotonic()

        print("Итоговая статистика:", system.stats)
        logger.info("Нагрузочное тестирование завершено")
        return

    worker = threading.Thread(
        target=system.run_forever,
        name="collection-worker",
        daemon=True,
    )

    worker.start()

    try:
        uvicorn.run(
            create_app(system),
            host=args.host,
            port=args.port,
        )
    finally:
        system.stop()
        worker.join(timeout=5)
        logger.info("Система сбора телеметрии остановлена")


if __name__ == "__main__":
    main()
