"""调度循环：定时消费队列与巡检健康状态，支持全局暂停与异常告警。"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from app.config import SETTINGS
from app.hub import heal, health
from app.hub.runner import drain_queue
from app.notify import notify


@dataclass
class ScheduledJob:
    name: str
    interval_sec: int
    fn: Callable
    last_run: float = 0.0


@dataclass
class HubScheduler:
    interval_sec: int = SETTINGS.scheduler_interval_sec
    jobs: list[ScheduledJob] = field(default_factory=list)

    def register(self, name: str, interval_sec: int, fn: Callable) -> None:
        self.jobs.append(ScheduledJob(name=name, interval_sec=interval_sec, fn=fn))

    def run_once(self, db=None, now_ts: float | None = None) -> dict:
        ts = now_ts if now_ts is not None else time.time()
        if heal.paused(db=db):
            return {"paused": True, "ran": []}

        ran = []
        for job in self.jobs:
            if (ts - job.last_run) < job.interval_sec:
                continue
            try:
                job.fn(db=db)
                job.last_run = ts
                ran.append(job.name)
            except Exception as exc:
                notify(f"调度任务 {job.name} 异常：{exc}", level="error")
        return {"paused": False, "ran": ran}

    def run_forever(self, db=None, max_ticks: int | None = None) -> None:
        notify(f"调度循环启动（间隔 {self.interval_sec}s）")
        ticks = 0
        try:
            while max_ticks is None or ticks < max_ticks:
                self.run_once(db=db)
                ticks += 1
                if max_ticks is not None and ticks >= max_ticks:
                    break
                time.sleep(self.interval_sec)
        except KeyboardInterrupt:
            notify("收到中断信号，调度循环安全退出")


def default_scheduler() -> HubScheduler:
    sched = HubScheduler(interval_sec=SETTINGS.scheduler_interval_sec)
    sched.register("drain_queue", SETTINGS.scheduler_interval_sec, lambda db=None: drain_queue(db=db))
    sched.register("health_guard", SETTINGS.scheduler_interval_sec, lambda db=None: health.guard(db=db))
    return sched
