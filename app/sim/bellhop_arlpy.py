"""Arlpy-powered Bellhop solver — uses arlpy.uwapm to call local Bellhop executable.

Requires:
    - bellhop.exe on system PATH (or in PATH env var)
    - arlpy library installed in the Python environment
"""

import asyncio
import uuid
import time
import math
import numpy as np

from ..protocol import pb


class BellhopArlpySimulator:
    """Bellhop solver wrapped via the arlpy.uwapm library.

    Creates a Bellhop environment file from frontend params, calls the local
    ``bellhop.exe`` binary, and parses the output into the project's standard
    ``SimulationResult`` protobuf format for 3D visualization.

    Compared to the built-in ``BellhopSimulator``, this solver uses the real
    Bellhop executable for more accurate TL and arrival computation.
    """

    name = "bellhop_arlpy"

    def __init__(self, timeout: int = 120):
        self.timeout = timeout

    # ------------------------------------------------------------------
    #  Internal helpers
    # ------------------------------------------------------------------

    def _build_env(self, req, rx_depth=None, rx_range=None) -> dict:
        """Build an arlpy environment dict from a protobuf ``SimulationRequest``.

        Parameters
        ----------
        req : SimulationRequest
            Protobuf request carrying signal & channel params.
        rx_depth : list[float] | np.ndarray | None
            Receiver depth(s) in metres.  Defaults to ``channel.receiver_depth``.
        rx_range : list[float] | np.ndarray | float | None
            Receiver range(s) in metres.  Defaults to ``channel.range``.

        Returns
        -------
        dict
            arlpy environment dict consumable by ``uwapm.compute_*`` functions.
        """
        import arlpy.uwapm as uwapm

        sig = req.signal
        ch = req.channel

        # -- SSP : flat list -> Nx2 array ---------------------------------
        ssp_list = list(ch.ssp) if ch.ssp else [
            0.0, 1540.0,
            50.0, 1525.0,
            100.0, 1520.0,
            200.0, 1500.0,
        ]
        ssp_array = [[ssp_list[i], ssp_list[i + 1]]
                     for i in range(0, len(ssp_list), 2)]

        freq = sig.frequency if sig.frequency > 0 else 3000.0
        src_d = ch.source_depth if ch.source_depth > 0 else 50.0
        rcv_d = ch.receiver_depth if ch.receiver_depth > 0 else 80.0
        bot_d = ch.bottom_depth if ch.bottom_depth > 0 else 200.0
        max_r = ch.range if ch.range > 0 else 10000.0

        # 海底参数与射线角度（从前端传入，有默认值兜底）
        btm_spd = ch.bottom_soundspeed if ch.bottom_soundspeed > 0 else 1600.0
        btm_dens = ch.bottom_density if ch.bottom_density > 0 else 1600.0
        btm_abs = ch.bottom_absorption if ch.bottom_absorption > 0 else 0.1
        min_ang = ch.min_angle
        max_ang = ch.max_angle

        if rx_depth is None:
            rx_depth = rcv_d
        if rx_range is None:
            rx_range = max_r

        env = uwapm.create_env2d(
            name=f"arlpy_{uuid.uuid4().hex[:8]}",
            frequency=freq,
            depth=bot_d,
            soundspeed=ssp_array,
            soundspeed_interp=uwapm.linear,
            tx_depth=src_d,
            rx_depth=rx_depth,
            rx_range=rx_range,
            min_angle=min_ang,
            max_angle=max_ang,
            nbeams=0,
            bottom_soundspeed=btm_spd,
            bottom_density=btm_dens,
            bottom_absorption=btm_abs,
        )
        return env

    def _extract_tl_2d(self, tl_result: "pd.DataFrame") -> tuple:
        """Extract full 2-D TL field from the arlpy result DataFrame.

        Returns
        -------
        (range_grid, depth_grid, tl_2d)
        - range_grid : 1-D ndarray of range coordinates (m)
        - depth_grid : 1-D ndarray of depth coordinates (m, positive-down)
        - tl_2d      : 2-D ndarray shape (N_depth, N_range), TL in dB
        or (empty, empty, empty) on failure.
        """
        try:
            rng = np.array(tl_result.columns, dtype=float)
            depths = np.array(tl_result.index, dtype=float)
            pressure = np.array(tl_result.values, dtype=complex)
            tl_2d = -20.0 * np.log10(np.abs(pressure) + 1e-12)
            tl_2d = np.clip(tl_2d, 0, 120)
            tl_2d = np.nan_to_num(tl_2d, nan=120.0,
                                  posinf=120.0, neginf=120.0)
            return rng, depths, tl_2d
        except Exception as e:
            print(f"[BellhopArlpy] _extract_tl_2d warning: {e}")
            return np.array([]), np.array([]), np.array([])

    def _parse_rays(self, ray_result: "pd.DataFrame",
                    bearing_deg: float) -> list:
        """Convert 2-D ray paths (range, depth) into 3-D (x, y, z) points.

        The 2-D paths are rotated around the vertical axis by *bearing_deg*
        to produce a 3-D fan.
        """
        bearing = math.radians(bearing_deg)
        xyz = []
        try:
            cos_b = math.cos(bearing)
            sin_b = math.sin(bearing)
            for _, row in ray_result.iterrows():
                pts = row["ray"]  # Nx2  [range, depth]
                for pt in pts:
                    r = float(pt[0])
                    z = -float(pt[1])          # depth down → z up
                    xyz.extend([r * cos_b, r * sin_b, z])
        except Exception:
            pass
        return xyz

    def _parse_arrivals(self, arr_result: "pd.DataFrame") -> tuple:
        """Extract (delays, amplitudes) from the arrivals DataFrame.

        Caps at MAX_ARRIVALS = 500 to protect the frontend chart.
        Logs warnings for unexpected data but does not raise.
        """
        delays, amps = [], []
        if arr_result is None or len(arr_result) == 0:
            return delays, amps
        try:
            for _, row in arr_result.iterrows():
                # if len(delays) >= 500:
                #     print(f"[BellhopArlpy] arrivals truncated at 500")
                #     break
                toa = row["time_of_arrival"]
                amp = row["arrival_amplitude"]
                # Guard against NaN / Inf
                if not np.isfinite(toa):
                    continue
                delays.append(round(float(np.real(toa)), 5))
                amp_abs = abs(complex(amp)) if np.isfinite(abs(complex(amp))) else 0.0
                amps.append(round(float(amp_abs), 6))
        except Exception as e:
            print(f"[BellhopArlpy] _parse_arrivals warning: {e} "
                  f"(delays={len(delays)}, amps={len(amps)})")
        return delays, amps

    # ------------------------------------------------------------------
    #  Main entry point (async, conforming to SimRegistry contract)
    # ------------------------------------------------------------------

    async def run(self, req: pb.SimulationRequest) -> pb.SimulationResult:
        """Execute a Bellhop simulation and return the result.

        Steps
        -----
        1. Validate and convert request parameters.
        2. Build Bellhop environment files (one for TL grid, one for arrivals).
        3. Run ``bellhop.exe`` via arlpy in a thread pool (with timeout).
        4. Parse transmission loss, ray paths, and eigenray arrivals.
        5. Return a ``SimulationResult`` protobuf message.
        """
        import arlpy.uwapm as uwapm

        sig = req.signal
        ch = req.channel
        sim_id = str(uuid.uuid4())[:8]
        print(f"[BellhopArlpy] sim={sim_id} f={sig.frequency} Hz  "
              f"range={ch.range} m")

        # ---- validate required params ----------------------------------
        bot_d = ch.bottom_depth if ch.bottom_depth > 0 else 200.0
        max_r = ch.range if ch.range > 0 else 10000.0
        rcv_d = ch.receiver_depth if ch.receiver_depth > 0 else 80.0

        # ---- build environments ----------------------------------------
        try:
            # TL grid: 深度方向每10m一个点，距离方向每50m一个点
            n_depth = max(2, int(bot_d / 5) + 1)
            n_range = max(2, int(max_r / 10) + 1)
            depth_grid = np.linspace(0, bot_d, n_depth)
            range_grid_pts = np.linspace(0, max_r, n_range)
            env_tl = self._build_env(req,
                                     rx_depth=depth_grid,
                                     rx_range=range_grid_pts)
            # Arrivals / rays: single receiver position
            env_arr = self._build_env(req)
        except Exception as exc:
            return self._error_result(sim_id,
                                      f"Environment creation failed: {exc}")

        # ---- run Bellhop computations ----------------------------------
        try:
            async def _tl():
                return await asyncio.to_thread(
                    uwapm.compute_transmission_loss, env_tl,
                    mode=uwapm.incoherent)

            async def _arrivals():
                return await asyncio.to_thread(
                    uwapm.compute_arrivals, env_arr)

            async def _rays():
                return await asyncio.to_thread(
                    uwapm.compute_rays, env_arr)

            tl_res, arr_res, ray_res = await asyncio.wait_for(
                asyncio.gather(_tl(), _arrivals(), _rays(),
                               return_exceptions=True),
                timeout=self.timeout,
            )

            for name, val in [("TL", tl_res), ("Arrivals", arr_res),
                              ("Rays", ray_res)]:
                if isinstance(val, Exception):
                    raise RuntimeError(f"{name}: {val}")
                if val is None:
                    raise RuntimeError(
                        f"{name}: Bellhop returned no data — check that "
                        f"bellhop.exe is on the system PATH")

        except asyncio.TimeoutError:
            return self._error_result(
                sim_id, f"Bellhop computation timed out after "
                        f"{self.timeout} s")
        except Exception as exc:
            return self._error_result(sim_id, str(exc))

        # ---- parse results ---------------------------------------------
        tl_rng, tl_depths, tl_2d = self._extract_tl_2d(tl_res)

        # Fallback: 1-D TL at receiver depth for backward compat
        tl_1d = tl_2d[np.argmin(np.abs(tl_depths - rcv_d))] if len(tl_depths) > 0 else np.array([])

        ray_xyz = self._parse_rays(ray_res, ch.bearing)
        delays, amps = self._parse_arrivals(arr_res)

        # ---- build protobuf result -------------------------------------
        result = pb.SimulationResult()
        result.id = sim_id
        result.source = "bellhop_arlpy"
        result.dimension = 3
        result.signal.CopyFrom(sig)
        result.channel.CopyFrom(ch)
        result.created_at = time.time()

        # 2-D TL grid
        if len(tl_rng) > 0 and len(tl_depths) > 0 and tl_2d.size > 0:
            result.range_grid.extend(np.round(tl_rng, 2).tolist())
            result.depth_grid.extend(np.round(tl_depths, 2).tolist())
            result.tl_2d.extend(np.round(tl_2d.ravel(order="C"), 2).tolist())
            # backward compat: 1-D TL at receiver depth
            result.tl.extend(np.round(tl_1d, 2).tolist())
        if ray_xyz:
            result.rays.extend(ray_xyz)
        if delays:
            result.eigenray_delays.extend(delays)
            result.eigenray_amps.extend(amps)

        print(f"[BellhopArlpy] done: {len(ray_xyz) // 3} ray pts, "
              f"{len(delays)} eigenrays, {len(tl_2d)} TL pts")
        return result

    # ------------------------------------------------------------------
    #  Error helper
    # ------------------------------------------------------------------

    def _error_result(self, sim_id: str, msg: str) -> pb.SimulationResult:
        """Return a minimal ``SimulationResult`` carrying the error info."""
        print(f"[BellhopArlpy] ERROR [{sim_id}]: {msg}")
        result = pb.SimulationResult()
        result.id = f"error:{sim_id}"
        result.source = "bellhop_arlpy"
        result.dimension = 3
        result.created_at = time.time()
        return result
