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
                    bearing_deg: float) -> tuple:
        """Convert 2-D ray paths (range, depth) into 3-D (x, y, z) points.

        Also returns per-ray metadata arrays in the same order as the
        groups appear in the flat ``xyz`` array.

        Returns (flat_xyz_list,
                 ray_surf_bounces_list, ray_bot_bounces_list,
                 ray_launch_angles_list).
        """
        bearing = math.radians(bearing_deg)
        xyz = []
        ray_launch_angles = []
        ray_surf_bounces = []
        ray_bot_bounces = []
        try:
            cos_b = math.cos(bearing)
            sin_b = math.sin(bearing)
            for _, row in ray_result.iterrows():
                pts = row["ray"]  # Nx2  [range, depth]
                for pt in pts:
                    r = float(pt[0])
                    z = -float(pt[1])          # depth down → z up
                    xyz.extend([r * cos_b, r * sin_b, z])
                # capture per-ray metadata from the ray DataFrame
                try:
                    ray_launch_angles.append(
                        round(float(row["angle_of_departure"]), 4))
                except Exception:
                    ray_launch_angles.append(0.0)
                try:
                    ray_surf_bounces.append(int(row["surface_bounces"]))
                except Exception:
                    ray_surf_bounces.append(0)
                try:
                    ray_bot_bounces.append(int(row["bottom_bounces"]))
                except Exception:
                    ray_bot_bounces.append(0)
        except Exception:
            pass
        return xyz, ray_surf_bounces, ray_bot_bounces, ray_launch_angles

    def _parse_arrivals(self, arr_result: "pd.DataFrame") -> tuple:
        """Extract (delays, amplitudes, launch_angles) from the arrivals DataFrame.

        Returns (delays, amps, launch_angles).
        """
        delays, amps, launch_angles = [], [], []
        if arr_result is None or len(arr_result) == 0:
            return delays, amps, launch_angles
        try:
            for _, row in arr_result.iterrows():
                toa = row["time_of_arrival"]
                amp = row["arrival_amplitude"]
                if not np.isfinite(toa):
                    continue
                delays.append(round(float(np.real(toa)), 5))
                amp_abs = abs(complex(amp)) if np.isfinite(abs(complex(amp))) else 0.0
                amps.append(round(float(amp_abs), 6))
                # extract launch angle for eigenray → ray matching
                try:
                    ang = row["angle_of_departure"]
                    launch_angles.append(
                        round(float(np.real(ang)), 4))
                except Exception:
                    launch_angles.append(0.0)
        except Exception as e:
            print(f"[BellhopArlpy] _parse_arrivals warning: {e} "
                  f"(delays={len(delays)}, amps={len(amps)})")
        return delays, amps, launch_angles

    def _compute_ir_grid(self, req, depth_grid, rx_range) -> tuple:
        """Compute depth-resolved impulse response at the receiver range.

        Creates a vertical receiver array across *depth_grid* and calls
        Bellhop once to get eigenray arrivals at every depth.  Arrivals
        are binned onto a regular time-delay grid and normalised to [0, 1].

        Returns
        -------
        (depths, delays, grid)
            depths  — list of depth coordinates (same as *depth_grid*)
            delays  — uniform delay grid (s)
            grid    — flattened 2-D array, row-major (depth × delay)
        or three empty lists on failure.
        """
        import arlpy.uwapm as uwapm

        try:
            env_ir = self._build_env(req,
                                    rx_depth=depth_grid,
                                    rx_range=rx_range)
            arr_res = uwapm.compute_arrivals(env_ir)
            if arr_res is None or len(arr_res) == 0:
                return [], [], []
            if "rx_depth" not in arr_res.columns:
                return [], [], []

            # Global min / max delay across all depths (use real part)
            delays_all = np.real(arr_res["time_of_arrival"].values)
            delays_all = delays_all[np.isfinite(delays_all)]
            if len(delays_all) == 0:
                return [], [], []
            t_min, t_max = float(delays_all.min()), float(delays_all.max())
            if t_max <= t_min:
                t_max = t_min + 0.1

            # 自适应时延网格点数：根据实际到达间隔中位数确定
            unique_delays = np.unique(delays_all)
            if len(unique_delays) > 1:
                gaps = np.diff(np.sort(unique_delays))
                median_gap = float(np.median(gaps))
                if median_gap > 0:
                    n_delay_bins = max(50, min(400,
                        int((t_max - t_min) / median_gap * 2)))
                else:
                    n_delay_bins = 100
            else:
                n_delay_bins = 50

            delay_grid = np.linspace(t_min, t_max, n_delay_bins)
            n_depths = len(depth_grid)
            ir_matrix = np.zeros((n_depths, n_delay_bins))

            for i, depth in enumerate(depth_grid):
                mask = np.abs(arr_res["rx_depth"].values -
                              float(depth)) < 0.5
                rows = arr_res[mask]
                for _, row in rows.iterrows():
                    delay = float(np.real(row["time_of_arrival"]))
                    amp = abs(complex(row["arrival_amplitude"]))
                    if not np.isfinite(delay) or not np.isfinite(amp):
                        continue
                    j = int(np.argmin(np.abs(delay_grid - delay)))
                    ir_matrix[i, j] += amp

            max_val = ir_matrix.max()
            if max_val > 0:
                ir_matrix = ir_matrix / max_val

            return (depth_grid.tolist(),
                    delay_grid.tolist(),
                    ir_matrix.ravel(order="C").tolist())

        except Exception as e:
            print(f"[BellhopArlpy] _compute_ir_grid warning: {e}")
            return [], [], []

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
            # TL grid: 深度方向每5m一个点，距离方向每10m一个点
            n_depth = max(2, int(bot_d / 5) + 1)
            n_range = max(2, int(max_r / 10) + 1)
            depth_grid = np.linspace(0, bot_d, n_depth)
            range_grid_pts = np.linspace(0, max_r, n_range)
            env_tl = self._build_env(req,
                                     rx_depth=depth_grid,
                                     rx_range=range_grid_pts)
            # Arrivals / rays: single receiver position
            env_arr = self._build_env(req)

            # IR vertical array: up to 40 depths for heatmap
            ir_n_depth = n_depth
            ir_depth_grid = np.linspace(0, bot_d, ir_n_depth)
            env_ir = self._build_env(req,
                                     rx_depth=ir_depth_grid,
                                     rx_range=max_r)
        except Exception as exc:
            return self._error_result(sim_id,
                                      f"Environment creation failed: {exc}")

        # ---- run Bellhop computations ----------------------------------
        try:
            async def _tl_inc():
                return await asyncio.to_thread(
                    uwapm.compute_transmission_loss, env_tl,
                    mode=uwapm.incoherent)

            async def _tl_coh():
                return await asyncio.to_thread(
                    uwapm.compute_transmission_loss, env_tl,
                    mode=uwapm.coherent)

            async def _arrivals():
                return await asyncio.to_thread(
                    uwapm.compute_arrivals, env_arr)

            async def _rays():
                return await asyncio.to_thread(
                    uwapm.compute_rays, env_arr)

            async def _ir():
                return await asyncio.to_thread(
                    uwapm.compute_arrivals, env_ir)

            tl_inc_res, tl_coh_res, arr_res, ray_res, ir_res = \
                await asyncio.wait_for(
                    asyncio.gather(_tl_inc(), _tl_coh(), _arrivals(),
                                   _rays(), _ir(),
                                   return_exceptions=True),
                    timeout=self.timeout,
                )

            for name, val in [("TL(incoh)", tl_inc_res),
                              ("TL(coh)", tl_coh_res),
                              ("Arrivals", arr_res),
                              ("Rays", ray_res), ("IR", ir_res)]:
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
        tl_rng, tl_depths, tl_2d = self._extract_tl_2d(tl_inc_res)
        _, _, tl_2d_coh = self._extract_tl_2d(tl_coh_res)

        # Fallback: 1-D TL at receiver depth for backward compat
        tl_1d = tl_2d[np.argmin(np.abs(tl_depths - rcv_d))] if len(tl_depths) > 0 else np.array([])

        ray_xyz, ray_surf_bounces, ray_bot_bounces, ray_launch_angles = \
            self._parse_rays(ray_res, ch.bearing)
        delays, amps, eigenray_launch_angles = self._parse_arrivals(arr_res)

        # ---- compute which ray groups are eigenrays (by nearest launch angle) ----
        eigenray_ray_indices = []
        if ray_launch_angles and eigenray_launch_angles:
            for ea in eigenray_launch_angles:
                diffs = [abs(ra - ea) for ra in ray_launch_angles]
                idx = diffs.index(min(diffs))
                if idx not in eigenray_ray_indices:
                    eigenray_ray_indices.append(idx)

        # ---- IR grid (depth-resolved impulse response) ------------------
        ir_depths, ir_delays, ir_grid = [], [], []
        if not isinstance(ir_res, Exception) and ir_res is not None:
            try:
                # Re-bin arrivals from the vertical-array env onto grid
                ir_depths, ir_delays, ir_grid = self._compute_ir_grid(
                    req, ir_depth_grid, max_r)
                if ir_depths:
                    print(f"[BellhopArlpy] IR grid: "
                          f"{len(ir_depths)} depths × {len(ir_delays)} delays")
            except Exception as e:
                print(f"[BellhopArlpy] IR grid parse warning: {e}")

        # ---- build protobuf result -------------------------------------
        result = pb.SimulationResult()
        result.id = sim_id
        result.source = "bellhop_arlpy"
        result.dimension = 3
        result.signal.CopyFrom(sig)
        result.channel.CopyFrom(ch)
        result.created_at = time.time()

        # 2-D TL grids (incoherent + coherent)
        if len(tl_rng) > 0 and len(tl_depths) > 0 and tl_2d.size > 0:
            result.range_grid.extend(np.round(tl_rng, 2).tolist())
            result.depth_grid.extend(np.round(tl_depths, 2).tolist())
            result.tl_2d.extend(np.round(tl_2d.ravel(order="C"), 2).tolist())
            # backward compat: 1-D TL at receiver depth
            result.tl.extend(np.round(tl_1d, 2).tolist())
            if tl_2d_coh.size == tl_2d.size:
                result.tl_2d_coherent.extend(
                    np.round(tl_2d_coh.ravel(order="C"), 2).tolist())
        if ray_xyz:
            result.rays.extend(ray_xyz)
        if delays:
            result.eigenray_delays.extend(delays)
            result.eigenray_amps.extend(amps)
            # debug: print(f"[BellhopArlpy] arrivals: {len(delays)} eigenrays, ...")
        if ray_surf_bounces or ray_bot_bounces:
            result.ray_surface_bounces.extend(ray_surf_bounces)
            result.ray_bottom_bounces.extend(ray_bot_bounces)
            # print(f"[BellhopArlpy] rays: {len(ray_launch_angles)} groups, "
            #       f"angles sample={ray_launch_angles[:5]}, "
            #       f"surf sample={ray_surf_bounces[:5]}")
        # eigenray ray indices (v2026-07)
        if eigenray_ray_indices:
            result.eigenray_ray_indices.extend(eigenray_ray_indices)
        if ir_depths:
            result.ir_depths.extend(ir_depths)
            result.ir_delays.extend(ir_delays)
            result.ir_grid.extend(ir_grid)

        print(f"[BellhopArlpy] done: {len(ray_xyz) // 3} ray pts, "
              f"{len(delays)} eigenrays, {len(tl_2d)} TL pts"
              f"{', IR ' + str(len(ir_depths)) + ' depths' if ir_depths else ''}"
              f"{', coherent' if tl_2d_coh.size == tl_2d.size else ''}")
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
