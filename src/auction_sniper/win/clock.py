"""系统时钟前移（clock warp）：只改本机时间，需要管理员权限。

用途（DS 创建版新增）：二级「外观购买」界面读到倒计时剩余 <=2.5s 时，立刻把本机
系统时钟**快进** N 秒，让基于本机时间的倒计时更快归零，并马上开始连点。

必须说清的边界：
* 只改本机时钟。游戏若用服务端时间判定，本机前移不会改变服务器口径；
* SetSystemTime 需要「更改系统时间」特权（SeSystemtimePrivilege），只有管理员
  进程才持有；提权失败会抛 ClockWarpError，由调用方降级回原来的 1s 触发；
* 前移后按 time.monotonic() 计时回正：目标是「若没前移、此刻应有的时间」，
  因此每轮抢购都不会把系统时间永久推快；未回正时再次前移也不会叠加（最多 seconds）；
* dry_run 下只记录计划，绝不调用 SetSystemTime。
"""

from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

PRIVILEGE_NAME = "SeSystemtimePrivilege"
SE_PRIVILEGE_ENABLED = 0x00000002
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
ERROR_NOT_ALL_ASSIGNED = 1300
# 前移上限：一次性大跳会打乱本机 TLS/日志/文件时间，5s 足够覆盖倒计时场景
MAX_WARP_S = 5.0


class ClockWarpError(RuntimeError):
    """系统时钟操作失败（无权限、参数越界、调用被拒等）。"""


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", ctypes.c_ushort),
        ("wMonth", ctypes.c_ushort),
        ("wDayOfWeek", ctypes.c_ushort),
        ("wDay", ctypes.c_ushort),
        ("wHour", ctypes.c_ushort),
        ("wMinute", ctypes.c_ushort),
        ("wSecond", ctypes.c_ushort),
        ("wMilliseconds", ctypes.c_ushort),
    ]


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_ulong), ("HighPart", ctypes.c_long)]


class _LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", _LUID), ("Attributes", ctypes.c_ulong)]


class _TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", ctypes.c_ulong), ("Privileges", _LUID_AND_ATTRIBUTES * 1)]


def _require_windows() -> None:
    if sys.platform != "win32":
        raise ClockWarpError("只有 Windows 支持修改系统时钟")


def enable_set_system_time_privilege() -> None:
    """为当前进程打开 SeSystemtimePrivilege；非管理员会失败。"""
    _require_windows()
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    handle = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(handle)
    ):
        raise ClockWarpError(f"OpenProcessToken 失败 (code={ctypes.get_last_error()})")
    try:
        luid = _LUID()
        if not advapi32.LookupPrivilegeValueW(None, PRIVILEGE_NAME, ctypes.byref(luid)):
            raise ClockWarpError(f"LookupPrivilegeValueW 失败 (code={ctypes.get_last_error()})")
        privileges = _TOKEN_PRIVILEGES()
        privileges.PrivilegeCount = 1
        privileges.Privileges[0].Luid = luid
        privileges.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        if not advapi32.AdjustTokenPrivileges(handle, False, ctypes.byref(privileges), 0, None, None):
            raise ClockWarpError(f"AdjustTokenPrivileges 失败 (code={ctypes.get_last_error()})")
        if ctypes.get_last_error() == ERROR_NOT_ALL_ASSIGNED:
            raise ClockWarpError("当前进程不是管理员，拿不到「更改系统时间」特权；请用管理员窗口运行")
    finally:
        kernel32.CloseHandle(handle)


def read_system_time() -> datetime:
    """读取本机系统时间（UTC，带时区）。"""
    _require_windows()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    st = _SYSTEMTIME()
    kernel32.GetSystemTime(ctypes.byref(st))
    return datetime(
        st.wYear,
        st.wMonth,
        st.wDay,
        st.wHour,
        st.wMinute,
        st.wSecond,
        st.wMilliseconds * 1000,
        tzinfo=timezone.utc,
    )


def write_system_time(moment: datetime) -> None:
    """把本机系统时间设为 moment（必须带时区；调用前需已打开特权）。"""
    _require_windows()
    if moment.tzinfo is None:
        raise ClockWarpError("设置系统时间必须带时区")
    utc = moment.astimezone(timezone.utc)
    st = _SYSTEMTIME()
    st.wYear = utc.year
    st.wMonth = utc.month
    st.wDay = utc.day
    st.wHour = utc.hour
    st.wMinute = utc.minute
    st.wSecond = utc.second
    st.wMilliseconds = utc.microsecond // 1000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetSystemTime.argtypes = [ctypes.POINTER(_SYSTEMTIME)]
    kernel32.SetSystemTime.restype = ctypes.c_int
    if not kernel32.SetSystemTime(ctypes.byref(st)):
        raise ClockWarpError(
            f"SetSystemTime 被拒绝 (code={ctypes.get_last_error()})；需要管理员权限，"
            "或系统时间被时间服务接管"
        )


class ClockWarp:
    """把本机系统时钟前移 N 秒，并在稍后按 monotonic 回正。

    now/setter/mono 可注入，便于在不改系统时间的前提下做测试。
    """

    def __init__(
        self,
        seconds: float = 2.0,
        *,
        restore_after_s: float = 3.0,
        state_path: Path | None = None,
        dry_run: bool = False,
        now: Callable[[], datetime] | None = None,
        setter: Callable[[datetime], None] | None = None,
        mono: Callable[[], float] = time.monotonic,
        privilege: Callable[[], None] | None = None,
        max_warp_s: float = MAX_WARP_S,
    ) -> None:
        if not 0 < seconds <= max_warp_s:
            raise ClockWarpError(f"前移秒数 {seconds} 超出允许范围 (0, {max_warp_s}]")
        self.seconds = float(seconds)
        self.restore_after_s = float(restore_after_s)
        self.state_path = Path(state_path) if state_path is not None else None
        self.dry_run = bool(dry_run)
        self._now = now or read_system_time
        self._setter = setter or write_system_time
        self._enable_privilege_fn = privilege or enable_set_system_time_privilege
        self._mono = mono
        self.warps: list[dict] = []
        self._base: tuple[float, datetime] | None = None
        self._privilege_ready = False
        self._lock = threading.RLock()
        self._timer: threading.Timer | None = None
        self._log = logger.bind(scope="clock")

    # ---- 对外接口 ----

    def warp(self, reason: str = "countdown") -> dict:
        """前移系统时钟 seconds 秒，返回本次记录（applied/simulated 表示是否真改）。"""
        with self._lock:
            previous = self._base
            if self._base is None:
                self._base = (self._mono(), self._now())
            mono0, real0 = self._base
            elapsed = max(0.0, self._mono() - mono0)
            target = real0 + timedelta(seconds=elapsed + self.seconds)
            entry: dict = {
                "reason": reason,
                "seconds": self.seconds,
                "offset_s": self.seconds,
                "real_utc": (real0 + timedelta(seconds=elapsed)).isoformat(),
                "target_utc": target.isoformat(),
                "applied": False,
                "simulated": False,
            }
            if self.dry_run:
                entry["simulated"] = True
            else:
                try:
                    self._ensure_privilege()
                    # 先持久化待回正标志，避免更改时钟后中途退出却没有记录。
                    if previous is None:
                        self._write_state(required=True)
                    self._setter(target)
                except Exception:
                    # 再次设置失败时，前一次成功的偏移仍然需要回正。
                    self._base = previous
                    self._write_state()
                    raise
                entry["applied"] = True
            self.warps.append(entry)
            self._write_state()
        if entry["applied"]:
            self._log.warning(
                f"系统时钟已前移 {self.seconds:.2f}s（{reason}）→ {entry['target_utc']}"
            )
        else:
            self._log.info(f"[dry-run] 计划前移系统时钟 {self.seconds:.2f}s（{reason}），未修改系统时间")
        if self.restore_after_s > 0:
            self._arm_restore()
        return entry

    def restore(self) -> dict | None:
        """把时钟拨回「若没前移、此刻应有的时间」。"""
        with self._lock:
            if self._base is None:
                return None
            mono0, real0 = self._base
            target = real0 + timedelta(seconds=max(0.0, self._mono() - mono0))
            entry: dict = {
                "offset_s": 0.0,
                "target_utc": target.isoformat(),
                "applied": False,
                "simulated": False,
            }
            if self.dry_run:
                entry["simulated"] = True
            else:
                self._ensure_privilege()
                self._setter(target)
                entry["applied"] = True
            self._base = None
            self._write_state()
        if entry["applied"]:
            self._log.info(f"系统时钟已回正到 {entry['target_utc']}")
        return entry

    def close(self) -> None:
        """取消回正计时器；仍有未回正的偏移时立即回正。"""
        with self._lock:
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        if self._base is not None:
            try:
                self.restore()
            except Exception as exc:  # noqa: BLE001 - 退出路径不抛
                self._log.error(f"退出前回正时钟失败（请手动对时）: {exc}")

    @property
    def pending_offset_s(self) -> float:
        return 0.0 if self._base is None else self.seconds

    # ---- 内部 ----

    def _ensure_privilege(self) -> None:
        if not self._privilege_ready:
            self._enable_privilege_fn()
            self._privilege_ready = True

    def _arm_restore(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            def restore_current():
                with self._lock:
                    if self._timer is timer:
                        self._restore_safely()

            timer = threading.Timer(self.restore_after_s, restore_current)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def _restore_safely(self) -> None:
        try:
            self.restore()
        except Exception as exc:  # noqa: BLE001 - 后台线程不抛
            self._log.error(f"系统时钟回正失败（请手动对时）: {exc}")

    def _write_state(self, *, required: bool = False) -> None:
        if self.state_path is None:
            return
        payload = {
            "seconds": self.seconds,
            "restore_after_s": self.restore_after_s,
            "dry_run": self.dry_run,
            "pending": self._base is not None,
            "warps": self.warps[-20:],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            if required:
                raise ClockWarpError(f"无法保存回正记录，已取消调时: {exc}") from exc
            self._log.warning(f"写时钟状态文件失败: {exc}")
