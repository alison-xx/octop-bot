"""Await side effects that must finish before releasing their owning resource."""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import Callable, Coroutine
from concurrent.futures import Executor, ThreadPoolExecutor
from functools import partial
from typing import Any

# Work done while holding an account lock. The default executor can fill up with threads that
# wait, directly or not, for that same lock; its holder must never queue behind them.
_LOCK_THREADS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="account-lock")


async def run_in[**P, T](
    executor: Executor, call: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """``asyncio.to_thread`` on a chosen executor."""
    context = contextvars.copy_context()
    bound = partial(call, *args, **kwargs)
    return await asyncio.get_running_loop().run_in_executor(executor, context.run, bound)


async def lock_thread[**P, T](call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run short blocking work for the holder (or a waiter) of an account lock."""
    return await run_in(_LOCK_THREADS, call, *args, **kwargs)


async def finish[T](operation: Coroutine[Any, Any, T]) -> T:
    """Finish a side effect, including when the caller is cancelled."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
        task.result()
        raise
