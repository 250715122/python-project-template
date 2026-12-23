"""定时任务独立进程入口。

用法：
    python scheduler.py          # 常驻，按 SCHEDULER_HOUR/MINUTE 执行
    python scheduler.py --once   # 立即执行一次后退出，便于验证与运维

不要由 Web worker 启动本进程；``SCHEDULER_ENABLED=false`` 时直接退出。
"""

import argparse
import asyncio

from loguru import logger

from app.core import config as config_module
from app.core import logging as app_logging
from app.tasks.scheduler import build_runtime
from app.tasks.scheduler import run_forever
from app.tasks.scheduler import run_maintenance_once


async def _run(once: bool) -> int:
    settings = config_module.load_settings()
    app_logging.setup_logging(settings.log)
    if not settings.scheduler.enabled:
        logger.info("定时任务未启用: SCHEDULER_ENABLED=false")
        return 0

    runtime = await build_runtime(settings)
    try:
        if once:
            result = await run_maintenance_once(runtime)
            logger.info(
                "单次清理结束: skipped={} retention_days={} days={} "
                "summaries={} deleted={}",
                result.skipped,
                result.retention_days,
                result.days_processed,
                result.summaries_written,
                result.details_deleted,
            )
            return 0
        await run_forever(settings, runtime)
        return 0
    finally:
        await runtime.close()


def main() -> int:
    """解析参数并运行。"""
    parser = argparse.ArgumentParser(description="定时任务独立进程")
    parser.add_argument(
        "--once",
        action="store_true",
        help="立即执行一次清理后退出",
    )
    args = parser.parse_args()
    try:
        return asyncio.run(_run(bool(args.once)))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
