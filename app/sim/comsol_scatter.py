"""
COMSOL 平面波散射求解器（父进程侧）。

职责：
1. 校验 ScatterConfig，自动估算计算域/PML/网格；
2. 管理持久化的 comsolmphserver（或连接外部 server）；
3. 用独立 Python 子进程运行 app.sim.comsol_job，实现硬超时与崩溃隔离；
4. 读取子进程返回的 SimulationResult，附加镜面反射声线。

注意：不要在模块顶层 import mph。主进程可能是 Python 3.9，而 MPh 需要 >=3.10；
MPh 只在子进程（COMSOL_PYTHON 指定的解释器）中导入。
"""

from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional, Tuple

from ..protocol import pb
from .comsol_model import ScatterParams
from .scatter_rays import trace_specular_rays


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT = 300
DEFAULT_STARTUP_TIMEOUT = 120


def _creation_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _error_result(sim_id: str, message: str) -> pb.SimulationResult:
    res = pb.SimulationResult()
    res.id = f"error:{sim_id}"
    res.source = "comsol_scatter"
    res.dimension = 2
    res.created_at = time.time()
    res.error = str(message)
    return res


class ComsolServerManager:
    """持久化 comsolmphserver 的启动/复用/关闭。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._port: Optional[int] = None
        self._owned = False
        self._log_fh = None
        self._bin_dir: Optional[str] = None

    # ── 路径解析 ────────────────────────────────────────────────
    def resolve_bin(self) -> Optional[str]:
        env_bin = os.getenv("COMSOL_BIN")
        if env_bin and os.path.isfile(os.path.join(env_bin, "comsolmphserver.exe")):
            return os.path.abspath(env_bin)

        home = os.getenv("COMSOL_HOME") or os.getenv("COMSOL_ROOT")
        if home:
            for candidate in (
                os.path.join(home, "bin", "win64"),
                os.path.join(home, "Multiphysics", "bin", "win64"),
            ):
                if os.path.isfile(os.path.join(candidate, "comsolmphserver.exe")):
                    return os.path.abspath(candidate)

        # Windows 注册表
        if os.name == "nt":
            try:
                import winreg

                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    for view in (
                        getattr(winreg, "KEY_WOW64_64KEY", 0),
                        getattr(winreg, "KEY_WOW64_32KEY", 0),
                    ):
                        try:
                            root = winreg.OpenKey(hive, r"SOFTWARE\COMSOL", 0, winreg.KEY_READ | view)
                        except OSError:
                            continue
                        try:
                            i = 0
                            while True:
                                try:
                                    sub = winreg.EnumKey(root, i)
                                except OSError:
                                    break
                                i += 1
                                try:
                                    with winreg.OpenKey(root, sub) as key:
                                        root_dir, _ = winreg.QueryValueEx(key, "COMSOLROOT")
                                except OSError:
                                    continue
                                for candidate in (
                                    os.path.join(root_dir, "bin", "win64"),
                                    os.path.join(root_dir, "Multiphysics", "bin", "win64"),
                                ):
                                    if os.path.isfile(os.path.join(candidate, "comsolmphserver.exe")):
                                        return os.path.abspath(candidate)
                        finally:
                            root.Close()
            except Exception:
                pass

        which = shutil.which("comsolmphserver")
        if which:
            return os.path.dirname(os.path.abspath(which))

        # 仅作为便利回退：扫描常见安装目录
        for pattern_root in ("D:/software/comsol", "C:/Program Files/COMSOL"):
            try:
                base = Path(pattern_root)
                if not base.is_dir():
                    continue
                for candidate in sorted(base.glob("COMSOL*/Multiphysics/bin/win64"), reverse=True):
                    if (candidate / "comsolmphserver.exe").is_file():
                        return str(candidate)
            except Exception:
                continue
        return None

    def _port_from_file(self, path: Path) -> Optional[int]:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        import re

        m = re.search(r"\d{2,5}", text)
        if not m:
            return None
        port = int(m.group(0))
        return port if 1 <= port <= 65535 else None

    def _tcp_ok(self, port: int, timeout: float = 1.0) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
                return True
        except OSError:
            return False

    # ── 生命周期 ────────────────────────────────────────────────
    def ensure(self) -> Tuple[int, bool, str]:
        """返回 (port, owned, bin_dir)。"""
        with self._lock:
            external = os.getenv("COMSOL_SERVER_PORT")
            if external:
                port = int(external)
                if not self._tcp_ok(port):
                    raise RuntimeError(
                        f"COMSOL_SERVER_PORT={port} is set but no server is listening"
                    )
                bin_dir = self.resolve_bin()
                if not bin_dir:
                    raise RuntimeError(
                        "COMSOL installation not found. Set COMSOL_BIN to the "
                        "'...\\Multiphysics\\bin\\win64' directory."
                    )
                return port, False, bin_dir

            if self._proc is not None and self._port is not None:
                if self._proc.poll() is None and self._tcp_ok(self._port):
                    return self._port, True, self._bin_dir or ""
                # 进程已退出/不可达，清理后重启
                self._stop_locked()

            bin_dir = self.resolve_bin()
            if not bin_dir:
                raise RuntimeError(
                    "COMSOL installation not found. Set COMSOL_BIN to the "
                    "'...\\Multiphysics\\bin\\win64' directory."
                )
            exe = os.path.join(bin_dir, "comsolmphserver.exe")
            if not os.path.isfile(exe):
                raise RuntimeError(f"comsolmphserver.exe not found under {bin_dir}")

            workdir = PROJECT_ROOT / "result" / "comsol" / "server"
            workdir.mkdir(parents=True, exist_ok=True)
            portfile = workdir / "server_port.txt"
            try:
                portfile.unlink()
            except OSError:
                pass
            log_path = workdir / "server.log"
            self._log_fh = open(log_path, "ab", buffering=0)
            cmd = [
                exe,
                "-port", "0",
                "-portfile", str(portfile),
                "-multi", "on",
                "-login", "auto",
                "-silent",
            ]
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(workdir),
                stdout=self._log_fh,
                stderr=subprocess.STDOUT,
                creationflags=_creation_flags(),
            )
            startup_timeout = int(os.getenv("COMSOL_STARTUP_TIMEOUT", str(DEFAULT_STARTUP_TIMEOUT)))
            deadline = time.time() + max(10, startup_timeout)
            port = None
            while time.time() < deadline:
                if self._proc.poll() is not None:
                    raise RuntimeError(
                        f"comsolmphserver exited with code {self._proc.returncode}; "
                        f"see {log_path}"
                    )
                port = self._port_from_file(portfile)
                if port and self._tcp_ok(port):
                    break
                time.sleep(0.25)
            if not port or not self._tcp_ok(port):
                self._stop_locked()
                raise RuntimeError(
                    f"comsolmphserver did not become ready within {startup_timeout}s; "
                    f"see {log_path}"
                )
            self._port = port
            self._owned = True
            self._bin_dir = bin_dir
            return port, True, bin_dir

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = None
        self._owned = False
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:
                pass
        if proc.poll() is None and os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    creationflags=_creation_flags(),
                )
            except Exception:
                pass
        elif proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def restart_if_owned(self) -> None:
        with self._lock:
            if self._owned:
                self._stop_locked()


_SERVER = ComsolServerManager()
atexit.register(_SERVER.stop)


class ComsolScatterSimulator:
    """SimRegistry 求解器：source == "comsol_scatter"。"""

    name = "comsol_scatter"

    def __init__(self) -> None:
        self.server = _SERVER
        self.timeout = int(os.getenv("COMSOL_JOB_TIMEOUT", str(DEFAULT_TIMEOUT)))
        self._python: Optional[str] = None
        self._python_error: Optional[str] = None
        self._python_checked = False

    async def run(self, req: pb.SimulationRequest) -> pb.SimulationResult:
        # 子进程是阻塞的；放到线程中，避免阻塞 worker 的事件循环
        return await asyncio.to_thread(self._run_blocking, req)

    # ── 解释器预检 ──────────────────────────────────────────────
    def _resolve_python(self) -> Tuple[Optional[str], Optional[str]]:
        if self._python_checked:
            return self._python, self._python_error
        self._python_checked = True
        python = os.getenv("COMSOL_PYTHON") or sys.executable
        code = (
            "import sys; "
            "assert sys.version_info >= (3, 10), sys.version; "
            "import mph, numpy, google.protobuf; "
            "print('ok')"
        )
        try:
            proc = subprocess.run(
                [python, "-c", code],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=_creation_flags(),
            )
            if proc.returncode == 0:
                self._python = python
                return python, None
            detail = (proc.stderr or proc.stdout or "").strip()[-800:]
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
        self._python_error = (
            f"COMSOL Python preflight failed for {python!r}: {detail}. "
            "MPh requires Python >= 3.10 and `pip install MPh`. "
            "Set COMSOL_PYTHON to a 3.10+ interpreter (e.g. "
            "D:/conda/envs/bellhop/python.exe)."
        )
        return None, self._python_error

    # ── 主流程 ──────────────────────────────────────────────────
    def _run_blocking(self, req: pb.SimulationRequest) -> pb.SimulationResult:
        sim_id = uuid.uuid4().hex[:8]
        try:
            params = ScatterParams.from_request(req, sim_id=sim_id)
        except ValueError as exc:
            return _error_result(sim_id, f"invalid scatter config: {exc}")

        python, py_err = self._resolve_python()
        if python is None:
            return _error_result(sim_id, py_err or "COMSOL Python not available")

        try:
            port, owned, bin_dir = self.server.ensure()
        except Exception as exc:  # noqa: BLE001
            return _error_result(sim_id, f"COMSOL server error: {exc}")

        workdir = PROJECT_ROOT / "result" / "comsol" / sim_id
        workdir.mkdir(parents=True, exist_ok=True)
        req_path = workdir / "request.bin"
        res_path = workdir / "response.bin"
        log_path = workdir / "job.log"
        req_path.write_bytes(req.SerializeToString())

        cmd = [
            python,
            "-m", "app.sim.comsol_job",
            "--request", str(req_path),
            "--response", str(res_path),
            "--port", str(port),
            "--comsol-bin", bin_dir,
            "--owned-server", "1" if owned else "0",
            "--sim-id", sim_id,
            "--workdir", str(workdir),
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                creationflags=_creation_flags(),
            )
            log_path.write_text(
                (proc.stdout or "") + ("\n--- stderr ---\n" + (proc.stderr or "") if proc.stderr else ""),
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            self.server.restart_if_owned()
            return _error_result(
                sim_id,
                f"COMSOL job timed out after {self.timeout}s; owned server was restarted",
            )
        except Exception as exc:  # noqa: BLE001
            return _error_result(sim_id, f"failed to launch COMSOL job: {exc}")

        if not res_path.is_file():
            tail = ""
            try:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
            except Exception:
                pass
            return _error_result(
                sim_id,
                f"COMSOL job produced no response (exit code {proc.returncode}): {tail}",
            )

        result = pb.SimulationResult()
        try:
            result.ParseFromString(res_path.read_bytes())
        except Exception as exc:  # noqa: BLE001
            return _error_result(sim_id, f"cannot parse COMSOL response: {exc}")

        if result.error:
            result.id = result.id or f"error:{sim_id}"
            result.source = "comsol_scatter"
            result.dimension = 2
            return result

        # 基本形状校验
        nr = int(result.scatter_field_nr)
        nz = int(result.scatter_field_nz)
        if nr <= 0 or nz <= 0 or len(result.scatter_field) != nr * nz:
            return _error_result(
                sim_id,
                f"invalid COMSOL field shape: nr={nr}, nz={nz}, "
                f"len={len(result.scatter_field)}",
            )

        # 附加镜面反射声线（纯 NumPy，失败不影响频域结果）
        try:
            flat, sizes = trace_specular_rays(
                geometry_type=params.geometry_type,
                radius=params.radius,
                length=params.length,
                z_center=params.z_center,
                n_rays=params.n_rays,
                domain_radius=params.rin,
            )
            result.scatter_rays.extend(float(v) for v in flat)
            result.scatter_ray_sizes.extend(int(v) for v in sizes)
        except Exception as exc:  # noqa: BLE001
            print(f"[comsol_scatter] ray generation warning: {exc}")

        result.id = sim_id
        result.source = "comsol_scatter"
        result.dimension = 2
        if not result.created_at:
            result.created_at = time.time()
        return result
