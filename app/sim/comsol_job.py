"""
COMSOL 散射求解子进程入口。

由 ``app/sim/comsol_scatter.py`` 通过 ``python -m app.sim.comsol_job`` 启动。
这样可以把 MPh/JPype 的阻塞调用隔离在子进程中，父进程可以用
``subprocess.run(timeout=...)`` 可靠地超时并杀掉卡死的求解。

用法（内部）：
    python -m app.sim.comsol_job --request req.bin --response res.bin \
        --port 2036 --comsol-bin D:/.../bin/win64 --owned-server 1 \
        --sim-id abcd1234 --workdir result/comsol/abcd1234
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import traceback


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description="COMSOL scatter job")
    parser.add_argument("--request", required=True)
    parser.add_argument("--response", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--comsol-bin", default="")
    parser.add_argument("--owned-server", type=int, default=0)
    parser.add_argument("--sim-id", default="unknown")
    parser.add_argument("--workdir", default="")
    return parser.parse_args(argv)


def _prepare_path(comsol_bin: str) -> None:
    """在 import mph 之前把 COMSOL bin 目录加入 PATH。"""
    if comsol_bin and os.path.isdir(comsol_bin):
        os.environ["PATH"] = comsol_bin + os.pathsep + os.environ.get("PATH", "")
    # 明确告诉 MPh/COMSOL 安装根目录（若用户提供）
    home = os.getenv("COMSOL_HOME")
    if home and os.path.isdir(home):
        os.environ.setdefault("COMSOL_HOME", home)


def _error_result(sim_id: str, message: str, req=None):
    from app.protocol import pb

    res = pb.SimulationResult()
    res.id = f"error:{sim_id}"
    res.source = "comsol_scatter"
    res.dimension = 2
    res.created_at = time.time()
    res.error = str(message)
    if req is not None:
        try:
            res.signal.CopyFrom(req.signal)
            res.channel.CopyFrom(req.channel)
        except Exception:
            pass
    return res


def _write_response(path: str, result) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(result.SerializeToString())


def main(argv=None) -> int:
    args = _parse_args(argv)
    _prepare_path(args.comsol_bin)

    from app.protocol import pb
    from app.sim.comsol_model import (
        ScatterParams,
        build_model,
        export_field_grid,
        parse_field_export,
        sample_arc,
        solve,
    )

    req = pb.SimulationRequest()
    try:
        with open(args.request, "rb") as fh:
            req.ParseFromString(fh.read())
    except Exception as exc:  # noqa: BLE001
        res = _error_result(args.sim_id, f"cannot read request: {exc}")
        _write_response(args.response, res)
        print(f"[comsol_job] request read failed: {exc}", file=sys.stderr)
        return 0

    client = None
    model = None
    try:
        import mph  # noqa: WPS433 (lazy import is intentional)

        print(f"[comsol_job] mph {mph.__version__}, connecting port {args.port}", flush=True)
        client = mph.Client(port=args.port)
        if args.owned_server:
            try:
                client.clear()
            except Exception:
                pass

        p = ScatterParams.from_request(req, sim_id=args.sim_id)
        workdir = args.workdir or os.path.dirname(os.path.abspath(args.response))
        os.makedirs(workdir, exist_ok=True)
        csv_path = os.path.join(workdir, "field.csv")

        model = client.create(f"scatter_{args.sim_id}")
        j = model.java
        build_model(j, p)
        solve(j)
        export_field_grid(j, p, csv_path)

        r_axis, z_axis, field = parse_field_export(csv_path)
        angles, pattern = sample_arc(r_axis, z_axis, field, p)

        res = pb.SimulationResult()
        res.id = args.sim_id
        res.source = "comsol_scatter"
        res.dimension = 2
        res.created_at = time.time()
        res.signal.CopyFrom(req.signal)
        res.channel.CopyFrom(req.channel)
        res.scatter_angles.extend(float(v) for v in angles)
        res.scatter_pattern.extend(float(v) for v in pattern)
        res.scatter_field.extend(float(v) for v in field.ravel(order="C"))
        res.scatter_field_r.extend(float(v) for v in r_axis)
        res.scatter_field_z.extend(float(v) for v in z_axis)
        res.scatter_field_nr = int(len(r_axis))
        res.scatter_field_nz = int(len(z_axis))
        res.error = ""
        _write_response(args.response, res)
        print(
            f"[comsol_job] done: {len(r_axis)}x{len(z_axis)} grid, "
            f"{len(angles)} angles",
            flush=True,
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        res = _error_result(args.sim_id, f"{type(exc).__name__}: {exc}", req=req)
        try:
            _write_response(args.response, res)
        except Exception:
            pass
        print(f"[comsol_job] failed: {exc}", file=sys.stderr, flush=True)
        return 0
    finally:
        if client is not None and model is not None:
            try:
                client.remove(model)
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
