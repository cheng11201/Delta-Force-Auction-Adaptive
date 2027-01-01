"""系统时钟由独立进程独占，命令管道断开时立即回正。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .clock import ClockWarp, ClockWarpError


class ClockClient:
    def __init__(self, seconds, restore_after_s, state_path, *, simulate=False):
        self.process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", __name__, str(seconds), str(restore_after_s),
             str(state_path), "simulate" if simulate else "live"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            self._reply()
        except BaseException:
            self.close()
            raise

    def _reply(self):
        raw = self.process.stdout.readline()
        if not raw:
            raise ClockWarpError("时钟进程已退出，请核对 Windows 时间")
        data = json.loads(raw)
        if "error" in data:
            raise ClockWarpError(data["error"])
        return data

    def warp(self, reason="countdown"):
        self.process.stdin.write("warp\n")
        self.process.stdin.flush()
        return self._reply()

    def close(self):
        self.process.stdin.close()
        status = self.process.wait(timeout=8)
        self.process.stdout.close()
        if status:
            raise ClockWarpError("时钟进程异常退出，请立即核对 Windows 时间")


def _reply(data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


def _serve(seconds, delay, path, simulate):
    import win32api
    import win32event
    import winerror

    # 命名对象的生命周期由系统管理；测试使用单独的命名空间。
    name = "Global\\AuctionSniperClockDS" + ("Simulation" if simulate else "")
    handle = win32event.CreateMutex(None, False, name)
    try:
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            _reply({"error": "已有时钟进程运行，拒绝重复启动"})
            return 0
        if path.exists():
            prior = json.loads(path.read_text(encoding="utf-8"))
            if prior.get("pending") and not prior.get("dry_run"):
                _reply({"error": "上次时钟未确认回正。请先同步 Windows 时间，核实后移走 " + str(path)})
                return 0
        clock = ClockWarp(seconds, restore_after_s=delay, state_path=path, dry_run=simulate)
        try:
            _reply({"ready": True})
            for line in sys.stdin:
                if line.strip() != "warp":
                    raise ClockWarpError("未知时钟指令")
                try:
                    entry = clock.warp()
                except Exception as exc:
                    _reply({"error": str(exc)})
                else:
                    _reply(entry)
        finally:
            clock.close()
            if clock.pending_offset_s:
                clock.restore()
        return 0
    finally:
        handle.Close()


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[4] not in ("live", "simulate"):
        raise SystemExit(2)
    raise SystemExit(_serve(float(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] == "simulate"))
