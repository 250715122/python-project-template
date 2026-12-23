"""登录锁定：内存实现的单元测试。"""

from app.modules.auth.lockout import MemoryLoginLockout


async def test_locks_after_threshold() -> None:
    lock = MemoryLoginLockout(max_failures=3, lock_seconds=60)
    assert not await lock.is_locked("alice", "1.1.1.1")
    for _ in range(3):
        await lock.record_failure("alice", "1.1.1.1")
    assert await lock.is_locked("alice", "1.1.1.1")
    assert await lock.is_locked("alice", "9.9.9.9")  # 账号锁
    assert await lock.is_locked("bob", "1.1.1.1")  # IP 锁


async def test_clear_unlocks() -> None:
    lock = MemoryLoginLockout(max_failures=2, lock_seconds=60)
    await lock.record_failure("alice", "1.1.1.1")
    await lock.record_failure("alice", "1.1.1.1")
    assert await lock.is_locked("alice", "1.1.1.1")
    await lock.clear("alice", "1.1.1.1")
    assert not await lock.is_locked("alice", "1.1.1.1")
