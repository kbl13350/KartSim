"""Map-agnostic & kart-agnostic C++/CUDA search orchestration wrapper with pure-CPU/PyTorch fallback.

Sinks heavy Python outer search loops (multi-step ``want_keys`` & ``macro`` batch rollouts,
CUDA Graph chunk capture/replay, VRAM ``SnapshotBank`` save/restore/gather/scatter/clone,
fused per-env ``airborne_starts`` / ``wall_hits`` / ``rescues`` / ``finish_tick`` / ``prog_m``
reduction, and early-stop when all envs finish or fail) into a single C++ entrypoint per
evaluation while automatically falling back to bit-equivalent pure-PyTorch/CPU execution when
``cuda_native`` is not compiled locally or ``CUDA_VISIBLE_DEVICES=""``.
"""

from __future__ import annotations

import os
import warnings
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import torch

_GLOBAL_RL_KEYS = frozenset({"shared_rng_state", "shortcut_choices", "shortcut_entries"})

_FALLBACK_ENV_TENSOR_ATTRS: tuple[str, ...] = (
    "pos",
    "pos_lo",
    "vel",
    "vel_lo",
    "ang",
    "right",
    "forward",
    "up",
    "hit",
    "normals",
    "comp",
    "delta",
    "avg_n",
    "sv",
    "aux",
    "grounded",
    "obstacle",
    "surface",
    "road_factor",
    "rail",
    "rail_id",
    "rc_id",
    "gravity",
    "special_n",
    "staged_f",
    "staged_t",
    "force",
    "torque",
    "held_keys",
    "ordered_held",
    "ordered_rescues",
    "ordered_valid",
    "ordered_acc_meta",
    "ordered_tacho_ms",
    "want_keys",
    "decoded",
    "acc_i32",
    "drift_time",
    "drift_dir",
    "speed_slots",
    "slot_dis",
    "nitro",
    "team_q",
    "team_q_len",
    "team_win_end",
    "anim_state",
    "anim_entered",
    "anim_override",
    "anim_last_ps",
    "saved_accel",
    "saved_drag",
    "last_pos",
    "route_sec",
    "route_lap",
    "route_local",
    "route_comp",
    "route_dist",
    "rl_sec",
    "rl_base",
    "sec_before",
    "steps",
    "wall_flag",
    "prev_act",
    "now_ms",
    "race_ms",
    "charger_exp",
    "low_spd_at",
    "shortcut_bonus",
    "shortcut_awarded",
    "rescues",
    "rescue_grace",
    "act_active",
    "ended",
    "dec_wall",
    "dec_rescued",
    "dec_nitro_grants",
    "macro_rdown_step",
    "macro_rdown_dir",
    "_k_running",
    "_k_pre_ps",
    "_k_acc_i32",
    "_k_acc_f32",
)


def _unwrap_base_env(vec_env: Any) -> Any:
    return getattr(vec_env, "vec_env", vec_env)


def _extract_native_env_dict(eng: Any) -> dict[str, Any]:
    """Read live ``env_d`` from ``CudaNativeEngine`` without rebuilding scene tensors or dropping pinned refs."""
    build_env = getattr(eng, "build_env_dict", None)
    if callable(build_env):
        return build_env()
    _, _, _, env_d = eng._build_dicts()
    return env_d


def discover_env_snapshot_tensors(
    vec_env: Any,
    extra_tensors: Sequence[torch.Tensor] | Mapping[str, torch.Tensor] | None = None,
) -> tuple[list[tuple[str, torch.Tensor]], torch.Tensor | None, torch.Tensor | None]:
    """Discover all per-env mutable state tensors + optional SoA ``(n_pack, f_pack)`` dynamically.

    Works identically across real ``GpuVecEnv`` / ``CudaNativeEngine`` instances and lightweight
    pure-CPU mock environments used in unit tests (zero hardcoded track or kart assumptions).
    """
    base = _unwrap_base_env(vec_env)
    envs = int(base.envs)
    items: list[tuple[str, torch.Tensor]] = []
    seen_ptrs: set[int] = set()

    def _add(name: str, t: Any) -> None:
        if not isinstance(t, torch.Tensor):
            return
        if t.ndim < 1 or int(t.shape[0]) < envs or t.numel() == 0:
            return
        t_slice = t if int(t.shape[0]) == envs else t[:envs]
        if not t_slice.is_contiguous():
            return
        ptr = int(t_slice.data_ptr())
        if ptr in seen_ptrs:
            return
        seen_ptrs.add(ptr)
        items.append((name, t_slice))

    ld = getattr(base, "live_device", None)
    n_pack: torch.Tensor | None = None
    f_pack: torch.Tensor | None = None

    if ld is not None:
        s_dict = getattr(ld, "s", None)
        if isinstance(s_dict, Mapping):
            key_fn = getattr(ld, "_state_tensor_keys", None)
            keys = tuple(key_fn()) if callable(key_fn) else tuple(s_dict.keys())
            for k in keys:
                if k in s_dict:
                    _add(f"ld.s.{k}", s_dict[k])
        for attr in ("now_i", "moto_i", "seconds", "fwd_in", "rev_in", "raw_steer", "inverted"):
            if hasattr(ld, attr):
                _add(f"ld.{attr}", getattr(ld, attr))

        np_cand = getattr(ld, "n_pack", None)
        if (
            isinstance(np_cand, torch.Tensor)
            and np_cand.ndim == 2
            and int(np_cand.shape[1]) >= envs
            and int(np_cand.stride(1)) == 1
            and np_cand.element_size() == 4
        ):
            n_pack = np_cand

        fp_cand = getattr(ld, "f_pack", None)
        if (
            isinstance(fp_cand, torch.Tensor)
            and fp_cand.ndim == 2
            and int(fp_cand.shape[1]) >= envs
            and int(fp_cand.stride(1)) == 1
            and fp_cand.element_size() == 4
        ):
            f_pack = fp_cand

    _add("rl.pos_lo", getattr(base, "pos_lo", None))
    _add("rl.vel_lo", getattr(base, "vel_lo", None))

    rl_fn = getattr(base, "_rl_state_tensors", None)
    if callable(rl_fn):
        for name, t in rl_fn().items():
            if name not in _GLOBAL_RL_KEYS and isinstance(t, torch.Tensor) and int(t.shape[0]) == envs:
                _add(f"rl.{name}", t)
    else:
        for attr in _FALLBACK_ENV_TENSOR_ATTRS:
            if hasattr(base, attr):
                _add(f"env.{attr}", getattr(base, attr))

    if extra_tensors is not None:
        if isinstance(extra_tensors, Mapping):
            for k, t in extra_tensors.items():
                _add(f"extra.{k}", t)
        else:
            for idx, t in enumerate(extra_tensors):
                _add(f"extra.{idx}", t)

    return items, n_pack, f_pack


def resolve_env_finish_line_prog(vec_env: Any, finish_line_prog: float | None = None) -> float:
    """Resolve finish-line progress (metres) dynamically from ``vec_env`` without hardcoded track constants."""
    if finish_line_prog is not None:
        return float(finish_line_prog)
    base = _unwrap_base_env(vec_env)
    for attr in ("total_route_m", "finish_line_prog"):
        v = getattr(base, attr, None)
        if isinstance(v, (int, float)) and float(v) > 0.0:
            return float(v)
    laps_raw = getattr(base, "env_laps", None)
    if laps_raw is None:
        opts = getattr(base, "options", None)
        laps_raw = getattr(opts, "laps", None) if opts is not None else None
    laps = float(max(1, int(laps_raw if laps_raw is not None else 1)))
    for attr in ("lap_length", "route_len"):
        v = getattr(base, attr, None)
        if isinstance(v, (int, float)) and float(v) > 0.0:
            return float(v) * laps
    gm = getattr(base, "gpu_meta", None)
    if gm is not None:
        for attr in ("lap_length", "lap_distance", "route_len"):
            v = getattr(gm, attr, None)
            if isinstance(v, (int, float)) and float(v) > 0.0:
                return float(v) * laps
    return 0.0


def _view_tensor_bytes_as_u8_rows(t: torch.Tensor, rows: int, row_bytes: int) -> torch.Tensor:
    contig = t if (t.is_contiguous() and (t.ndim == 0 or int(t.stride(-1)) == 1)) else t.contiguous()
    return contig.view(torch.uint8).reshape(rows, row_bytes)


def _same_itemsize_int_dtype(t: torch.Tensor) -> torch.dtype:
    es = int(t.element_size())
    if es == 4:
        return torch.int32
    if es == 8:
        return torch.int64
    if es == 2:
        return torch.int16
    if es == 1:
        return torch.uint8
    raise ValueError(f"Unsupported tensor element_size={es}")


class SnapshotBank:
    """Bit-exact flat ``(capacity, row_u32)`` ``int32`` SnapshotBank with C++ CUDA acceleration & CPU fallback.

    Preserves 100% ``0-ULP`` bit patterns across ``float32``, ``float64``, ``int32``, ``int64``,
    ``uint8``, and ``bool`` tensors (including ``-0.0``, subnormals, and NaNs), plus transposed
    SoA ``n_pack`` / ``f_pack`` arrays. Supports ``save`` / ``capture``, ``restore``, ``gather``,
    ``scatter``, and race-free overlapping ``clone_slots``.
    """

    def __init__(
        self,
        vec_env: Any | None = None,
        *,
        row_major_items: Sequence[tuple[str, torch.Tensor]] | None = None,
        n_pack: torch.Tensor | None = None,
        f_pack: torch.Tensor | None = None,
        envs: int | None = None,
        extra_tensors: Sequence[torch.Tensor] | Mapping[str, torch.Tensor] | None = None,
        cpp_ext: Any | None = None,
        force_cpu_fallback: bool = False,
    ) -> None:
        if row_major_items is None:
            if vec_env is None:
                raise ValueError("SnapshotBank requires either vec_env or row_major_items")
            items, disc_np, disc_fp = discover_env_snapshot_tensors(vec_env, extra_tensors=extra_tensors)
            if n_pack is None:
                n_pack = disc_np
            if f_pack is None:
                f_pack = disc_fp
            if envs is None:
                envs = int(_unwrap_base_env(vec_env).envs)
        else:
            items = list(row_major_items)
            if envs is None:
                if not items:
                    raise ValueError("SnapshotBank envs must be specified when row_major_items is empty")
                envs = int(items[0][1].shape[0])

        self.num_envs: int = int(envs)
        if self.num_envs <= 0:
            raise ValueError(f"SnapshotBank envs must be > 0, got {self.num_envs}")

        self._items: list[tuple[str, torch.Tensor]] = []
        self._row_u32: list[int] = []
        self._off_u32: list[int] = []
        self._row_bytes: list[int] = []
        seen_ptrs: set[int] = set()
        dev: torch.device | None = None
        cur_off = 0
        sig_entries: list[tuple[str, int]] = []

        for name, raw_t in items:
            t_slice = raw_t if int(raw_t.shape[0]) == self.num_envs else raw_t[: self.num_envs]
            if not t_slice.is_contiguous():
                raise ValueError(f"SnapshotBank requires contiguous per-env tensor slice: {name}")
            ptr = int(t_slice.data_ptr())
            if ptr in seen_ptrs:
                continue
            seen_ptrs.add(ptr)
            if dev is None:
                dev = t_slice.device
            elif t_slice.device != dev:
                raise ValueError(f"SnapshotBank tensor device mismatch for {name}: {t_slice.device} vs {dev}")
            rb = (int(t_slice.numel()) // self.num_envs) * int(t_slice.element_size())
            rw = (rb + 3) // 4
            self._items.append((name, t_slice))
            self._row_u32.append(rw)
            self._off_u32.append(cur_off)
            self._row_bytes.append(rb)
            sig_entries.append((name, rw))
            cur_off += rw

        self._n_pack: torch.Tensor | None = n_pack
        self._f_pack: torch.Tensor | None = f_pack
        self._n_pack_off = cur_off
        self._n_pack_rows = 0
        if n_pack is not None:
            if dev is None:
                dev = n_pack.device
            elif n_pack.device != dev:
                raise ValueError("n_pack device mismatch in SnapshotBank")
            self._n_pack_rows = int(n_pack.shape[0])
            sig_entries.append(("soa.n_pack", self._n_pack_rows))
            cur_off += self._n_pack_rows

        self._f_pack_off = cur_off
        self._f_pack_rows = 0
        if f_pack is not None:
            if dev is None:
                dev = f_pack.device
            elif f_pack.device != dev:
                raise ValueError("f_pack device mismatch in SnapshotBank")
            self._f_pack_rows = int(f_pack.shape[0])
            sig_entries.append(("soa.f_pack", self._f_pack_rows))
            cur_off += self._f_pack_rows

        if dev is None or cur_off <= 0:
            raise ValueError("SnapshotBank discovered zero state tensors to manage")

        self.device: torch.device = dev
        self.row_u32: int = cur_off
        self.num_tensors: int = len(self._items)
        self.layout_sig: tuple[int, tuple[tuple[str, int], ...]] = (self.row_u32, tuple(sig_entries))

        self._cpp_bank: Any | None = None
        if (
            (not force_cpu_fallback)
            and cpp_ext is not None
            and hasattr(cpp_ext, "KartSnapshotBank")
            and self.device.type == "cuda"
        ):
            self._cpp_bank = cpp_ext.KartSnapshotBank(
                [t for _, t in self._items],
                self.num_envs,
                self._n_pack,
                self._f_pack,
            )

    @property
    def is_cpp_native(self) -> bool:
        return self._cpp_bank is not None

    def _norm_idx(self, indices: Any, limit: int | None = None) -> torch.Tensor | None:
        if indices is None:
            return None
        if isinstance(indices, int):
            i = (indices + limit) if (limit is not None and indices < 0) else indices
            return torch.tensor([i], dtype=torch.long, device=self.device)
        if isinstance(indices, slice):
            if limit is None:
                raise ValueError("Slice index requires known bound")
            start, stop, step = indices.indices(limit)
            return torch.arange(start, stop, step, dtype=torch.long, device=self.device)
        if isinstance(indices, torch.Tensor):
            t = indices.to(device=self.device, dtype=torch.long, non_blocking=(indices.device == self.device))
            t = t.unsqueeze(0) if t.ndim == 0 else t.reshape(-1)
        else:
            t = torch.as_tensor(indices, dtype=torch.long, device=self.device).reshape(-1)
        if limit is not None and t.numel() > 0:
            t = torch.where(t < 0, t + int(limit), t)
        return t.contiguous()

    def _check_bank(self, bank: torch.Tensor, name: str = "bank") -> None:
        if not isinstance(bank, torch.Tensor):
            raise TypeError(f"{name} must be a torch.Tensor, got {type(bank).__name__}")
        if bank.device != self.device:
            raise ValueError(f"{name} device {bank.device} != SnapshotBank device {self.device}")
        if bank.dtype != torch.int32 or not bank.is_contiguous():
            raise ValueError(f"{name} must be contiguous int32, got {bank.dtype} (contig={bank.is_contiguous()})")
        if bank.ndim != 2 or int(bank.shape[1]) != self.row_u32:
            raise ValueError(f"Expected {name} shape (*, {self.row_u32}), got {tuple(bank.shape)}")

    def alloc_bank(self, capacity: int) -> torch.Tensor:
        cap = int(capacity)
        if cap < 0:
            raise ValueError(f"SnapshotBank capacity must be >= 0, got {cap}")
        if self._cpp_bank is not None:
            return self._cpp_bank.alloc_bank(cap)
        return torch.empty((cap, self.row_u32), dtype=torch.int32, device=self.device)

    def save(
        self,
        bank: torch.Tensor | None = None,
        env_indices: Any = None,
        bank_indices: Any = None,
    ) -> torch.Tensor:
        src = self._norm_idx(env_indices, self.num_envs)
        dst = self._norm_idx(
            bank_indices,
            int(bank.shape[0]) if isinstance(bank, torch.Tensor) and bank.ndim >= 1 else None,
        )
        if self._cpp_bank is not None:
            return self._cpp_bank.save(bank, src, dst)

        if src is None:
            src = torch.arange(self.num_envs, dtype=torch.long, device=self.device)
        M = int(src.numel())
        if bank is None:
            bank = self.alloc_bank(M)
            dst = None
        else:
            self._check_bank(bank, "bank")
            if dst is None:
                if M > int(bank.shape[0]):
                    raise ValueError(f"SnapshotBank capacity {bank.shape[0]} < {M}")
            elif int(dst.numel()) != M:
                raise ValueError(f"bank_indices len {dst.numel()} != env_indices len {M}")

        if M == 0:
            return bank

        full_ident_src = (env_indices is None) and (M == self.num_envs)
        stage = (
            bank[:M]
            if dst is None
            else torch.empty((M, self.row_u32), dtype=torch.int32, device=self.device)
        )

        for (_, t_slice), off_w, rw, rb in zip(self._items, self._off_u32, self._row_u32, self._row_bytes):
            src_rows = t_slice if full_ident_src else t_slice.index_select(0, src)
            dst_col = stage[:, off_w : off_w + rw]
            if rb == rw * 4:
                raw_dt = _same_itemsize_int_dtype(src_rows)
                contig = (
                    src_rows
                    if (src_rows.is_contiguous() and int(src_rows.stride(-1)) == 1)
                    else src_rows.contiguous()
                )
                dst_col.copy_(contig.view(raw_dt).view(torch.int32).reshape(M, rw))
            else:
                src_u8 = _view_tensor_bytes_as_u8_rows(src_rows, M, rb)
                pad_u8 = torch.zeros((M, rw * 4), dtype=torch.uint8, device=self.device)
                pad_u8[:, :rb].copy_(src_u8)
                dst_col.copy_(pad_u8.view(torch.int32))

        if self._n_pack is not None:
            np_i32 = self._n_pack.view(torch.int32)
            cols = np_i32[:, : self.num_envs] if full_ident_src else np_i32.index_select(1, src)
            stage[:, self._n_pack_off : self._n_pack_off + self._n_pack_rows].copy_(cols.transpose(0, 1))

        if self._f_pack is not None:
            fp_i32 = self._f_pack.view(torch.int32)
            cols = fp_i32[:, : self.num_envs] if full_ident_src else fp_i32.index_select(1, src)
            stage[:, self._f_pack_off : self._f_pack_off + self._f_pack_rows].copy_(cols.transpose(0, 1))

        if dst is not None:
            bank.index_copy_(0, dst, stage)
        return bank

    capture = save

    def restore(
        self,
        bank: torch.Tensor,
        src_indices: Any = None,
        dst_indices: Any = None,
    ) -> None:
        self._check_bank(bank, "bank")
        snap_count = int(bank.shape[0])
        s_idx = self._norm_idx(src_indices, snap_count)
        d_idx = self._norm_idx(dst_indices, self.num_envs)
        if self._cpp_bank is not None:
            self._cpp_bank.restore(bank, s_idx, d_idx)
            return

        full_dst = False
        if s_idx is None and d_idx is None:
            full_dst = True
            d_idx = torch.arange(self.num_envs, dtype=torch.long, device=self.device)
            if snap_count == self.num_envs:
                s_idx = d_idx
            elif snap_count == 1:
                s_idx = torch.zeros((self.num_envs,), dtype=torch.long, device=self.device)
            else:
                raise ValueError(f"Snapshot size {snap_count} != env count {self.num_envs}")
        elif d_idx is None:
            full_dst = True
            d_idx = torch.arange(self.num_envs, dtype=torch.long, device=self.device)
            assert s_idx is not None
            if int(s_idx.numel()) == 1 and self.num_envs > 1:
                s_idx = s_idx.expand(self.num_envs).contiguous()
            elif int(s_idx.numel()) != self.num_envs:
                raise ValueError(f"src_indices len {s_idx.numel()} != env count {self.num_envs}")
        elif s_idx is None:
            M = int(d_idx.numel())
            if snap_count == 1:
                s_idx = torch.zeros((M,), dtype=torch.long, device=self.device)
            elif snap_count == M:
                s_idx = torch.arange(M, dtype=torch.long, device=self.device)
            else:
                raise ValueError(f"Snapshot size {snap_count} != dst_indices len {M}")
        else:
            M = int(d_idx.numel())
            if int(s_idx.numel()) == 1 and M > 1:
                s_idx = s_idx.expand(M).contiguous()
            elif int(s_idx.numel()) != M:
                raise ValueError(f"src_indices len {s_idx.numel()} != dst_indices len {M}")

        M = int(d_idx.numel())
        if M == 0:
            return

        direct_ident = (src_indices is None) and (dst_indices is None) and (snap_count == self.num_envs)
        rows = bank if direct_ident else bank.index_select(0, s_idx)

        for (_, t_slice), off_w, rw, rb in zip(self._items, self._off_u32, self._row_u32, self._row_bytes):
            src_col = rows[:, off_w : off_w + rw].contiguous()
            raw_dt = _same_itemsize_int_dtype(t_slice)
            elems_per_row = int(t_slice.numel()) // self.num_envs
            if rb == rw * 4:
                dst_raw = t_slice.view(raw_dt).reshape(self.num_envs, elems_per_row)
                src_raw = src_col.view(raw_dt).reshape(M, elems_per_row)
                if full_dst:
                    dst_raw.copy_(src_raw)
                else:
                    dst_raw.index_copy_(0, d_idx, src_raw)
            else:
                src_u8 = src_col.view(torch.uint8)[:, :rb].contiguous().view(raw_dt).reshape(M, elems_per_row)
                dst_raw = t_slice.view(raw_dt).reshape(self.num_envs, elems_per_row)
                if full_dst:
                    dst_raw.copy_(src_u8)
                else:
                    dst_raw.index_copy_(0, d_idx, src_u8)

        if self._n_pack is not None:
            np_i32 = self._n_pack.view(torch.int32)
            src_np = rows[:, self._n_pack_off : self._n_pack_off + self._n_pack_rows].transpose(0, 1)
            if full_dst:
                np_i32[:, : self.num_envs].copy_(src_np)
            else:
                np_i32.index_copy_(1, d_idx, src_np.contiguous())

        if self._f_pack is not None:
            fp_i32 = self._f_pack.view(torch.int32)
            src_fp = rows[:, self._f_pack_off : self._f_pack_off + self._f_pack_rows].transpose(0, 1)
            if full_dst:
                fp_i32[:, : self.num_envs].copy_(src_fp)
            else:
                fp_i32.index_copy_(1, d_idx, src_fp.contiguous())

    def gather(
        self,
        src_bank: torch.Tensor,
        src_indices: Any,
        dst_bank: torch.Tensor | None = None,
    ) -> torch.Tensor:
        self._check_bank(src_bank, "src_bank")
        s_idx = self._norm_idx(src_indices, int(src_bank.shape[0]))
        if s_idx is None:
            raise ValueError("gather requires non-None src_indices")
        if self._cpp_bank is not None:
            return self._cpp_bank.gather(src_bank, s_idx, dst_bank)

        M = int(s_idx.numel())
        if dst_bank is None:
            if M == 0:
                return self.alloc_bank(0)
            return src_bank.index_select(0, s_idx).contiguous()

        self._check_bank(dst_bank, "dst_bank")
        if int(dst_bank.shape[0]) < M:
            raise ValueError(f"dst_bank capacity {dst_bank.shape[0]} < {M}")
        if M > 0:
            gathered = src_bank.index_select(0, s_idx).contiguous()
            dst_bank[:M].copy_(gathered)
        return dst_bank

    def scatter(
        self,
        src_bank: torch.Tensor,
        dst_bank: torch.Tensor,
        src_indices: Any = None,
        dst_indices: Any = None,
    ) -> torch.Tensor:
        self._check_bank(src_bank, "src_bank")
        self._check_bank(dst_bank, "dst_bank")
        s_idx = self._norm_idx(src_indices, int(src_bank.shape[0]))
        d_idx = self._norm_idx(dst_indices, int(dst_bank.shape[0]))
        if self._cpp_bank is not None:
            return self._cpp_bank.scatter(src_bank, dst_bank, s_idx, d_idx)

        if d_idx is None:
            d_idx = torch.arange(int(dst_bank.shape[0]), dtype=torch.long, device=self.device)
        M = int(d_idx.numel())
        if M == 0:
            return dst_bank

        if s_idx is None:
            if int(src_bank.shape[0]) == 1 and M > 1:
                s_idx = torch.zeros((M,), dtype=torch.long, device=self.device)
            else:
                if int(src_bank.shape[0]) < M:
                    raise ValueError(f"src_bank capacity {src_bank.shape[0]} < {M}")
                s_idx = torch.arange(M, dtype=torch.long, device=self.device)
        else:
            if int(s_idx.numel()) == 1 and M > 1:
                s_idx = s_idx.expand(M).contiguous()
            elif int(s_idx.numel()) != M:
                raise ValueError(f"src_indices len {s_idx.numel()} != dst_indices len {M}")

        staged = src_bank.index_select(0, s_idx).contiguous()
        if dst_indices is None and M == int(dst_bank.shape[0]):
            dst_bank.copy_(staged)
        else:
            dst_bank.index_copy_(0, d_idx, staged)
        return dst_bank

    def clone_slots(
        self,
        bank: torch.Tensor,
        src_indices: Any,
        dst_indices: Any,
    ) -> torch.Tensor:
        return self.scatter(bank, bank, src_indices=src_indices, dst_indices=dst_indices)


class CudaSearchOrchestrator:
    """Unified C++/CUDA Search Orchestrator with automatic pure-CPU/PyTorch fallback.

    Collapses multi-step ``want_keys`` & ``macro`` search outer loops into 1 C++ call per batch
    evaluation when ``cuda_native`` is active on a CUDA GPU, and runs the exact same numerical
    contract on pure PyTorch/CPU when ``cuda_native`` is not built locally or under
    ``CUDA_VISIBLE_DEVICES=""``. Set ``strict_native=True`` when CUDA attachment is mandatory;
    attachment failures are recorded in ``last_attach_error`` and raised instead of falling back.
    """

    def __init__(
        self,
        vec_env: Any,
        *,
        extra_snapshot_tensors: Sequence[torch.Tensor] | Mapping[str, torch.Tensor] | None = None,
        block_threads: int = 64,
        default_chunk_k: int = 40,
        use_cuda_graph: bool = True,
        force_cpu_fallback: bool = False,
        strict_native: bool = False,
        cache_dir: str | os.PathLike | None = None,
        verbose: bool = False,
    ) -> None:
        if block_threads not in (32, 64):
            raise ValueError(f"block_threads must be 32 or 64, got {block_threads}")
        self.vec_env = vec_env
        self._base_env = _unwrap_base_env(vec_env)
        self.envs: int = int(self._base_env.envs)
        self.device: torch.device = torch.device(getattr(self._base_env, "device", "cpu"))
        self.block_threads: int = int(block_threads)
        self.default_chunk_k: int = max(1, int(default_chunk_k))
        self.use_cuda_graph: bool = bool(use_cuda_graph)
        self._extra_snapshot_tensors = extra_snapshot_tensors
        self._force_cpu_fallback: bool = bool(force_cpu_fallback)
        self.strict_native: bool = bool(strict_native)
        self.last_attach_error: str | None = None

        self._native_engine: Any | None = None
        self._cpp_ext: Any | None = None
        self._cpp_orch: Any | None = None

        if not self._force_cpu_fallback and self.device.type == "cuda":
            if torch.cuda.is_available():
                self._try_bind_cpp_native(cache_dir=cache_dir, verbose=verbose)
            else:
                self.last_attach_error = (
                    "KartSearchOrchestrator native attach unavailable: CUDA device requested but CUDA is not available"
                )
                warnings.warn(self.last_attach_error, RuntimeWarning, stacklevel=2)
                if self.strict_native:
                    raise RuntimeError(self.last_attach_error)
        elif self.strict_native:
            reason = "force_cpu_fallback=True" if self._force_cpu_fallback else f"device={self.device} is not CUDA"
            self.last_attach_error = f"KartSearchOrchestrator native attach unavailable: strict_native requires CUDA ({reason})"
            warnings.warn(self.last_attach_error, RuntimeWarning, stacklevel=2)
            raise RuntimeError(self.last_attach_error)

        self.snapshot_bank = SnapshotBank(
            self._base_env,
            extra_tensors=self._snapshot_extra_tensors(extra_snapshot_tensors),
            cpp_ext=self._cpp_ext,
            force_cpu_fallback=(self._cpp_orch is None),
        )
        if self._cpp_orch is not None and self.snapshot_bank._cpp_bank is not None:
            env_d = _extract_native_env_dict(self._native_engine)
            self._cpp_orch.rebind(self._native_engine.ctx, env_d, self.snapshot_bank._cpp_bank)

    def _try_bind_cpp_native(
        self,
        *,
        cache_dir: str | os.PathLike | None,
        verbose: bool,
    ) -> None:
        try:
            if __package__:
                from .loader import CudaNativeEngine
            else:
                from loader import CudaNativeEngine  # type: ignore[no-redef]

            if isinstance(self.vec_env, CudaNativeEngine):
                eng = self.vec_env
            elif isinstance(getattr(self.vec_env, "_cuda_native_engine", None), CudaNativeEngine):
                eng = self.vec_env._cuda_native_engine
            else:
                eng = CudaNativeEngine(
                    self._base_env,
                    block_threads=self.block_threads,
                    cache_dir=cache_dir,
                    verbose=verbose,
                )
            ext = getattr(eng, "ext", None)
            required = ("KartSearchOrchestrator", "KartSnapshotBank")
            missing = [name for name in required if ext is None or not hasattr(ext, name)]
            if missing:
                extension_name = "<missing>" if ext is None else type(ext).__name__
                raise RuntimeError(
                    f"native extension {extension_name} is missing required binding(s): {', '.join(missing)}"
                )
            env_d = _extract_native_env_dict(eng)
            self._native_engine = eng
            self._cpp_ext = ext
            self._cpp_orch = ext.KartSearchOrchestrator(eng.ctx, env_d, None)
        except Exception as exc:
            self.last_attach_error = f"KartSearchOrchestrator native attach failed: {type(exc).__name__}: {exc}"
            warnings.warn(self.last_attach_error, RuntimeWarning, stacklevel=2)
            if self.strict_native:
                raise RuntimeError(self.last_attach_error) from exc
            self._native_engine = None
            self._cpp_ext = None
            self._cpp_orch = None

    def _snapshot_extra_tensors(
        self,
        explicit: Sequence[torch.Tensor] | Mapping[str, torch.Tensor] | None = None,
    ) -> Mapping[str, torch.Tensor] | Sequence[torch.Tensor] | None:
        extras: dict[str, torch.Tensor] = {}
        if isinstance(explicit, Mapping):
            extras.update({str(k): v for k, v in explicit.items() if isinstance(v, torch.Tensor)})
        elif explicit is not None:
            extras.update({f"explicit_{i}": v for i, v in enumerate(explicit) if isinstance(v, torch.Tensor)})
        if self._native_engine is not None:
            fn = getattr(self._native_engine, "dynamic_state_tensors", None)
            if callable(fn):
                extras.update(fn())
        return extras or None

    @property
    def is_cpp_native(self) -> bool:
        return self._cpp_orch is not None

    @property
    def has_fused_cuda_kernels(self) -> bool:
        if self._cpp_orch is None:
            return False
        return bool(self._cpp_orch.has_fused_cuda_kernels())

    @property
    def graph_cache_size(self) -> int:
        if self._cpp_orch is None:
            return 0
        return int(self._cpp_orch.graph_cache_size)

    @property
    def snapshot_row_u32(self) -> int:
        return self.snapshot_bank.row_u32

    @property
    def decision_dt_ms(self) -> float:
        tick_ms = float(getattr(self._base_env, "tick_ms", 8))
        repeat = float(getattr(self._base_env, "repeat", 1))
        return tick_ms * repeat

    def resolve_finish_line_prog(self, finish_line_prog: float | None = None) -> float:
        return resolve_env_finish_line_prog(self._base_env, finish_line_prog)

    def refresh_bindings(self) -> None:
        if self._native_engine is not None and self._cpp_orch is not None:
            self._native_engine.refresh_bindings()
            self.snapshot_bank = SnapshotBank(
                self._base_env,
                extra_tensors=self._snapshot_extra_tensors(),
                cpp_ext=self._cpp_ext,
                force_cpu_fallback=False,
            )
            env_d = _extract_native_env_dict(self._native_engine)
            self._cpp_orch.rebind(self._native_engine.ctx, env_d, self.snapshot_bank._cpp_bank)
        else:
            self.snapshot_bank = SnapshotBank(
                self._base_env,
                extra_tensors=self._snapshot_extra_tensors(),
                force_cpu_fallback=True,
            )

    def reset_graphs(self) -> None:
        if self._cpp_orch is not None:
            self._cpp_orch.reset_graphs()

    def close(self) -> None:
        self.reset_graphs()

    # ------------------------------------------------------------------
    # SnapshotBank High-Level Entrypoints (Zero Python Loops)
    # ------------------------------------------------------------------
    def alloc_snapshot_bank(self, capacity: int) -> torch.Tensor:
        return self.snapshot_bank.alloc_bank(capacity)

    def save_snapshot(
        self,
        bank: torch.Tensor | None = None,
        env_indices: Any = None,
        bank_indices: Any = None,
    ) -> torch.Tensor:
        return self.snapshot_bank.save(bank=bank, env_indices=env_indices, bank_indices=bank_indices)

    def capture_into_bank(
        self,
        bank: torch.Tensor,
        env_indices: Any = None,
        bank_indices: Any = None,
    ) -> torch.Tensor:
        return self.snapshot_bank.save(bank=bank, env_indices=env_indices, bank_indices=bank_indices)

    def restore_snapshot(
        self,
        bank: torch.Tensor,
        src_indices: Any = None,
        dst_indices: Any = None,
    ) -> None:
        self.snapshot_bank.restore(bank, src_indices=src_indices, dst_indices=dst_indices)

    def gather_snapshots(
        self,
        src_bank: torch.Tensor,
        src_indices: Any,
        dst_bank: torch.Tensor | None = None,
    ) -> torch.Tensor:
        return self.snapshot_bank.gather(src_bank, src_indices, dst_bank=dst_bank)

    def scatter_snapshots(
        self,
        src_bank: torch.Tensor,
        dst_bank: torch.Tensor,
        src_indices: Any = None,
        dst_indices: Any = None,
    ) -> torch.Tensor:
        return self.snapshot_bank.scatter(
            src_bank, dst_bank, src_indices=src_indices, dst_indices=dst_indices
        )

    def clone_snapshot_slots(
        self,
        bank: torch.Tensor,
        src_indices: Any,
        dst_indices: Any,
    ) -> torch.Tensor:
        return self.snapshot_bank.clone_slots(bank, src_indices, dst_indices)

    # ------------------------------------------------------------------
    # Multi-Step want_keys Batch Replay & Candidate Evaluation
    # ------------------------------------------------------------------
    def _normalize_wk_seq(
        self,
        wk_seq: torch.Tensor | np.ndarray,
        *,
        time_major: bool,
        broadcast_single_wk: bool,
    ) -> tuple[torch.Tensor, bool]:
        B = self.envs
        if isinstance(wk_seq, torch.Tensor):
            t = wk_seq
            if t.device != self.device:
                target_dt = t.dtype if t.dtype in (torch.uint8, torch.int32) else torch.uint8
                t = t.to(device=self.device, dtype=target_dt, non_blocking=(t.device == self.device))
            elif t.dtype not in (torch.uint8, torch.int32):
                t = t.to(dtype=torch.uint8)
        else:
            arr = np.asarray(wk_seq)
            dt = np.int32 if arr.dtype == np.int32 else np.uint8
            t = torch.as_tensor(np.ascontiguousarray(arr, dtype=dt), device=self.device)

        if t.ndim == 2:
            if int(t.shape[1]) != 7:
                raise ValueError(f"Expected 2D wk_seq of shape (T, 7), got {tuple(t.shape)}")
            if B == 1:
                return t.unsqueeze(1), True
            if broadcast_single_wk:
                return t.unsqueeze(1).expand(int(t.shape[0]), B, 7).contiguous(), True
            raise ValueError(
                f"2D wk_seq of shape {tuple(t.shape)} requires envs==1 (got {B}) or broadcast_single_wk=True"
            )

        if t.ndim != 3 or int(t.shape[2]) != 7:
            raise ValueError(f"Expected 3D wk_seq with trailing dim 7, got {tuple(t.shape)}")

        if time_major:
            if int(t.shape[1]) != B:
                raise ValueError(f"Expected time-major wk_seq of shape (T, {B}, 7), got {tuple(t.shape)}")
            return t, True
        if int(t.shape[0]) != B:
            raise ValueError(f"Expected batch-major wk_seq of shape ({B}, T, 7), got {tuple(t.shape)}")
        return t, False

    def _normalize_opt_active_mask(self, active_mask: Any) -> torch.Tensor | None:
        if active_mask is None:
            return None
        if isinstance(active_mask, torch.Tensor):
            am = active_mask.to(
                device=self.device,
                dtype=torch.int32,
                non_blocking=(active_mask.device == self.device),
            )
        else:
            am = torch.as_tensor(active_mask, dtype=torch.int32, device=self.device)
        if tuple(am.shape) != (self.envs,):
            raise ValueError(f"Expected active_mask of shape ({self.envs},), got {tuple(am.shape)}")
        return am if am.is_contiguous() else am.contiguous()

    @staticmethod
    def _format_metrics_output(
        raw: Mapping[str, Any],
        *,
        clone_outputs: bool,
        return_numpy: bool,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(v, torch.Tensor):
                if return_numpy:
                    out[k] = v.detach().cpu().numpy().copy()
                elif clone_outputs:
                    out[k] = v.clone()
                else:
                    out[k] = v
            else:
                out[k] = v
        return out

    def rollout_want_keys_batch(
        self,
        wk_seq: torch.Tensor | np.ndarray,
        *,
        time_major: bool = True,
        broadcast_single_wk: bool = False,
        active_mask: Any = None,
        restore_bank: torch.Tensor | None = None,
        parent_indices: Any = None,
        capture_out_bank: torch.Tensor | None = None,
        capture_bank_indices: Any = None,
        base_tick: int = 0,
        finish_line_prog: float | None = None,
        heavy_wall_slam_kmh: float = 25.0,
        max_wall_hits: int = -1,
        max_rescues: int = -1,
        max_airborne_starts: int = -1,
        deactivate_done: bool = True,
        deactivate_on_fail: bool = True,
        early_stop: bool = True,
        early_stop_check_interval: int = 1,
        audit_airborne: bool = True,
        run_fast_tail: bool = True,
        chunk_k: int | None = None,
        use_cuda_graph: bool | None = None,
        block_threads: int | None = None,
        clone_outputs: bool = False,
        return_numpy: bool = False,
    ) -> dict[str, Any]:
        """Execute a multi-step ``want_keys`` batch rollout with snapshot hooks, metric reduction, & early-stop."""
        wk_t, eff_tm = self._normalize_wk_seq(
            wk_seq, time_major=bool(time_major), broadcast_single_wk=bool(broadcast_single_wk)
        )
        act_t = self._normalize_opt_active_mask(active_mask)
        fin_prog = self.resolve_finish_line_prog(finish_line_prog)
        eff_chunk_k = self.default_chunk_k if chunk_k is None else max(1, int(chunk_k))
        eff_graph = self.use_cuda_graph if use_cuda_graph is None else bool(use_cuda_graph)
        eff_blk = self.block_threads if block_threads is None else int(block_threads)
        if int(early_stop_check_interval) < 0:
            raise ValueError("early_stop_check_interval must be >= 0")

        base = self._base_env
        has_ar = hasattr(base, "auto_reset")
        prev_ar = bool(getattr(base, "auto_reset", False)) if has_ar else False
        if has_ar and prev_ar:
            base.auto_reset = False

        try:
            if self._cpp_orch is not None:
                p_idx_t = (
                    self.snapshot_bank._norm_idx(
                        parent_indices,
                        int(restore_bank.shape[0]) if restore_bank is not None else None,
                    )
                    if parent_indices is not None
                    else None
                )
                c_idx_t = (
                    self.snapshot_bank._norm_idx(
                        capture_bank_indices,
                        int(capture_out_bank.shape[0]) if capture_out_bank is not None else None,
                    )
                    if capture_bank_indices is not None
                    else None
                )
                raw = self._cpp_orch.rollout_want_keys_batch(
                    wk_t,
                    bool(eff_tm),
                    act_t,
                    restore_bank,
                    p_idx_t,
                    capture_out_bank,
                    c_idx_t,
                    int(base_tick),
                    float(fin_prog),
                    float(heavy_wall_slam_kmh),
                    int(max_wall_hits),
                    int(max_rescues),
                    int(max_airborne_starts),
                    bool(deactivate_done),
                    bool(deactivate_on_fail),
                    bool(early_stop),
                    bool(audit_airborne),
                    bool(run_fast_tail),
                    int(eff_chunk_k),
                    bool(eff_graph),
                    int(eff_blk),
                    bool(clone_outputs and not return_numpy),
                    int(early_stop_check_interval),
                )
                return self._format_metrics_output(
                    raw, clone_outputs=False, return_numpy=bool(return_numpy)
                )

            raw_cpu = self._rollout_want_keys_fallback(
                wk_t,
                time_major=eff_tm,
                active_mask=act_t,
                restore_bank=restore_bank,
                parent_indices=parent_indices,
                capture_out_bank=capture_out_bank,
                capture_bank_indices=capture_bank_indices,
                base_tick=int(base_tick),
                finish_line_prog=float(fin_prog),
                heavy_wall_slam_kmh=float(heavy_wall_slam_kmh),
                max_wall_hits=int(max_wall_hits),
                max_rescues=int(max_rescues),
                max_airborne_starts=int(max_airborne_starts),
                deactivate_done=bool(deactivate_done),
                deactivate_on_fail=bool(deactivate_on_fail),
                early_stop=bool(early_stop),
                early_stop_check_interval=int(early_stop_check_interval),
                chunk_k=int(eff_chunk_k),
                audit_airborne=bool(audit_airborne),
                run_fast_tail=bool(run_fast_tail),
            )
            return self._format_metrics_output(
                raw_cpu, clone_outputs=bool(clone_outputs), return_numpy=bool(return_numpy)
            )
        finally:
            if has_ar and prev_ar:
                base.auto_reset = prev_ar

    evaluate_sequences = rollout_want_keys_batch

    # ------------------------------------------------------------------
    # Multi-Segment Reactive Macro Batch Replay & Evaluation
    # ------------------------------------------------------------------
    def rollout_macro_batch(
        self,
        macro_cfg: torch.Tensor | np.ndarray,
        segment_ticks: Sequence[int] | int,
        *,
        active_mask: Any = None,
        restore_bank: torch.Tensor | None = None,
        parent_indices: Any = None,
        capture_stage_bank: torch.Tensor | None = None,
        capture_out_bank: torch.Tensor | None = None,
        seed_wk_k: torch.Tensor | np.ndarray | None = None,
        seed_shift: torch.Tensor | np.ndarray | None = None,
        record_wk: bool = False,
        reset_rdown_state: bool = False,
        base_tick: int = 0,
        base_seg_step: int = 0,
        finish_line_prog: float | None = None,
        heavy_wall_slam_kmh: float = 25.0,
        max_wall_hits: int = -1,
        max_rescues: int = -1,
        deactivate_done: bool = True,
        deactivate_on_fail: bool = True,
        early_stop: bool = True,
        early_stop_check_interval: int = 1,
        run_fast_tail: bool = True,
        block_threads: int | None = None,
        clone_outputs: bool = False,
        return_numpy: bool = False,
    ) -> dict[str, Any]:
        """Execute 1 or more reactive V19 macro segments with snapshot hooks, metric reduction, & early-stop."""
        seg_list = [int(segment_ticks)] if isinstance(segment_ticks, int) else [int(x) for x in segment_ticks]
        if not seg_list or any(s < 0 for s in seg_list):
            raise ValueError(f"Invalid segment_ticks: {segment_ticks!r}")
        n_segs = len(seg_list)

        mcfg_t = torch.as_tensor(macro_cfg, dtype=torch.float32, device=self.device)
        if mcfg_t.ndim == 2:
            if int(mcfg_t.shape[0]) != self.envs or int(mcfg_t.shape[1]) not in (8, 10):
                raise ValueError(f"Expected 2D macro_cfg ({self.envs}, 10), got {tuple(mcfg_t.shape)}")
            if int(mcfg_t.shape[1]) == 8:
                pad = torch.zeros((self.envs, 2), dtype=torch.float32, device=self.device)
                mcfg_t = torch.cat([mcfg_t, pad], dim=1)
        elif mcfg_t.ndim == 3:
            if int(mcfg_t.shape[0]) != n_segs or int(mcfg_t.shape[1]) != self.envs or int(mcfg_t.shape[2]) not in (8, 10):
                raise ValueError(
                    f"Expected 3D macro_cfg ({n_segs}, {self.envs}, 10), got {tuple(mcfg_t.shape)}"
                )
            if int(mcfg_t.shape[2]) == 8:
                pad = torch.zeros((n_segs, self.envs, 2), dtype=torch.float32, device=self.device)
                mcfg_t = torch.cat([mcfg_t, pad], dim=2)
        else:
            raise ValueError(f"macro_cfg must be 2D or 3D, got {tuple(mcfg_t.shape)}")
        mcfg_t = mcfg_t.contiguous()

        act_t = self._normalize_opt_active_mask(active_mask)
        fin_prog = self.resolve_finish_line_prog(finish_line_prog)
        eff_blk = self.block_threads if block_threads is None else int(block_threads)
        if int(early_stop_check_interval) < 0:
            raise ValueError("early_stop_check_interval must be >= 0")

        seed_t: torch.Tensor | None = None
        if seed_wk_k is not None:
            seed_t = torch.as_tensor(seed_wk_k, dtype=torch.int32, device=self.device).contiguous()
        shift_t: torch.Tensor | None = None
        if seed_shift is not None:
            shift_t = torch.as_tensor(seed_shift, dtype=torch.int32, device=self.device).contiguous()

        base = self._base_env
        has_ar = hasattr(base, "auto_reset")
        prev_ar = bool(getattr(base, "auto_reset", False)) if has_ar else False
        if has_ar and prev_ar:
            base.auto_reset = False

        try:
            if self._cpp_orch is not None:
                p_idx_t = (
                    self.snapshot_bank._norm_idx(
                        parent_indices,
                        int(restore_bank.shape[0]) if restore_bank is not None else None,
                    )
                    if parent_indices is not None
                    else None
                )
                raw = self._cpp_orch.rollout_macro_batch(
                    mcfg_t,
                    seg_list,
                    act_t,
                    restore_bank,
                    p_idx_t,
                    capture_stage_bank,
                    capture_out_bank,
                    seed_t,
                    shift_t,
                    bool(record_wk),
                    bool(reset_rdown_state),
                    int(base_tick),
                    int(base_seg_step),
                    float(fin_prog),
                    float(heavy_wall_slam_kmh),
                    int(max_wall_hits),
                    int(max_rescues),
                    bool(deactivate_done),
                    bool(deactivate_on_fail),
                    bool(early_stop),
                    bool(run_fast_tail),
                    int(eff_blk),
                    bool(clone_outputs and not return_numpy),
                    int(early_stop_check_interval),
                )
                return self._format_metrics_output(
                    raw, clone_outputs=False, return_numpy=bool(return_numpy)
                )

            raw_cpu = self._rollout_macro_fallback(
                mcfg_t,
                seg_list,
                active_mask=act_t,
                restore_bank=restore_bank,
                parent_indices=parent_indices,
                capture_stage_bank=capture_stage_bank,
                capture_out_bank=capture_out_bank,
                seed_wk_k=seed_t,
                seed_shift=shift_t,
                record_wk=bool(record_wk),
                reset_rdown_state=bool(reset_rdown_state),
                base_tick=int(base_tick),
                base_seg_step=int(base_seg_step),
                finish_line_prog=float(fin_prog),
                heavy_wall_slam_kmh=float(heavy_wall_slam_kmh),
                max_wall_hits=int(max_wall_hits),
                max_rescues=int(max_rescues),
                deactivate_done=bool(deactivate_done),
                deactivate_on_fail=bool(deactivate_on_fail),
                early_stop=bool(early_stop),
                early_stop_check_interval=int(early_stop_check_interval),
                chunk_k=max(1, len(seg_list)),
                run_fast_tail=bool(run_fast_tail),
            )
            return self._format_metrics_output(
                raw_cpu, clone_outputs=bool(clone_outputs), return_numpy=bool(return_numpy)
            )
        finally:
            if has_ar and prev_ar:
                base.auto_reset = prev_ar

    evaluate_macros = rollout_macro_batch

    # ------------------------------------------------------------------
    # Pure-PyTorch / Pure-CPU Reference Fallback (100% Bit-Exact Contract)
    # ------------------------------------------------------------------
    def _read_env_speed_kmh(self) -> torch.Tensor:
        B = self.envs
        base = self._base_env
        ld = getattr(base, "live_device", None)
        np_t = getattr(ld, "n_pack", None) if ld is not None else None
        if isinstance(np_t, torch.Tensor) and np_t.ndim == 2 and int(np_t.shape[0]) > 57:
            return np_t[57, :B].to(dtype=torch.float32)
        spd = getattr(base, "speed_kmh", None)
        if isinstance(spd, torch.Tensor):
            return spd[:B].to(dtype=torch.float32)
        s = getattr(ld, "s", None) if ld is not None else None
        vel = s.get("vel") if isinstance(s, Mapping) else getattr(base, "vel", None)
        if isinstance(vel, torch.Tensor):
            return torch.linalg.vector_norm(vel[:B].to(dtype=torch.float32), dim=-1) * 3.6
        return torch.zeros((B,), dtype=torch.float32, device=self.device)

    def _read_env_b50(self) -> torch.Tensor:
        B = self.envs
        base = self._base_env
        ld = getattr(base, "live_device", None)
        np_t = getattr(ld, "n_pack", None) if ld is not None else None
        if isinstance(np_t, torch.Tensor) and np_t.ndim == 2 and int(np_t.shape[0]) > 34:
            return np_t[34, :B].to(dtype=torch.float32)
        b50 = getattr(base, "b50", None)
        if isinstance(b50, torch.Tensor):
            return b50[:B].to(dtype=torch.float32)
        return torch.zeros((B,), dtype=torch.float32, device=self.device)

    def _read_env_ps(self) -> torch.Tensor:
        B = self.envs
        base = self._base_env
        ld = getattr(base, "live_device", None)
        np_t = getattr(ld, "n_pack", None) if ld is not None else None
        if isinstance(np_t, torch.Tensor) and np_t.ndim == 2 and int(np_t.shape[0]) > 35:
            return np_t[35, :B].to(dtype=torch.float32)
        ps = getattr(base, "ps", None)
        if isinstance(ps, torch.Tensor):
            return ps[:B].to(dtype=torch.float32)
        return torch.zeros((B,), dtype=torch.float32, device=self.device)

    def _read_env_grounded_4w(self) -> torch.Tensor:
        B = self.envs
        base = self._base_env
        ld = getattr(base, "live_device", None)
        s = getattr(ld, "s", None) if ld is not None else None
        hit = s.get("hit") if isinstance(s, Mapping) else getattr(base, "hit", None)
        if isinstance(hit, torch.Tensor) and hit.ndim == 2 and int(hit.shape[1]) >= 4:
            return (hit[:B, :4] > 0.5).all(dim=1)
        return torch.ones((B,), dtype=torch.bool, device=self.device)

    def _read_env_wall_hit(self) -> torch.Tensor:
        B = self.envs
        base = self._base_env
        w = torch.zeros((B,), dtype=torch.bool, device=self.device)
        for attr in ("dec_wall", "wall_flag"):
            t = getattr(base, attr, None)
            if isinstance(t, torch.Tensor):
                w = w | (t[:B] != 0)
        ld = getattr(base, "live_device", None)
        fp_t = getattr(ld, "f_pack", None) if ld is not None else None
        if isinstance(fp_t, torch.Tensor) and fp_t.ndim == 2 and int(fp_t.shape[0]) > 25:
            w = w | (fp_t[25, :B] > 0.5)
        return w

    def _read_env_1d_f32(self, attr: str) -> torch.Tensor:
        t = getattr(self._base_env, attr, None)
        if isinstance(t, torch.Tensor):
            return t[: self.envs].to(dtype=torch.float32)
        return torch.zeros((self.envs,), dtype=torch.float32, device=self.device)

    def _read_env_1d_i32(self, attr: str) -> torch.Tensor:
        t = getattr(self._base_env, attr, None)
        if isinstance(t, torch.Tensor):
            return t[: self.envs].to(dtype=torch.int32)
        return torch.zeros((self.envs,), dtype=torch.int32, device=self.device)

    def _rollout_want_keys_fallback(
        self,
        wk_t: torch.Tensor,
        *,
        time_major: bool,
        active_mask: torch.Tensor | None,
        restore_bank: torch.Tensor | None,
        parent_indices: Any,
        capture_out_bank: torch.Tensor | None,
        capture_bank_indices: Any,
        base_tick: int,
        finish_line_prog: float,
        heavy_wall_slam_kmh: float,
        max_wall_hits: int,
        max_rescues: int,
        max_airborne_starts: int,
        deactivate_done: bool,
        deactivate_on_fail: bool,
        early_stop: bool,
        early_stop_check_interval: int,
        chunk_k: int,
        audit_airborne: bool,
        run_fast_tail: bool,
    ) -> dict[str, Any]:
        B = self.envs
        dev = self.device
        if restore_bank is not None:
            self.snapshot_bank.restore(restore_bank, src_indices=parent_indices, dst_indices=None)

        wk_tm = wk_t if time_major else wk_t.permute(1, 0, 2)
        T = int(wk_tm.shape[0])

        zeros_i32 = torch.zeros((B,), dtype=torch.int32, device=dev)
        zeros_f32 = torch.zeros((B,), dtype=torch.float32, device=dev)

        if active_mask is not None:
            active_cur = (active_mask != 0).to(dtype=torch.int32)
        else:
            active_cur = torch.ones((B,), dtype=torch.int32, device=dev)

        airborne_starts = torch.zeros((B,), dtype=torch.int32, device=dev)
        wall_hits = torch.zeros((B,), dtype=torch.int32, device=dev)
        heavy_slams = torch.zeros((B,), dtype=torch.int32, device=dev)
        max_wall_drop_kmh = torch.zeros((B,), dtype=torch.float32, device=dev)
        rescues_base = self._read_env_1d_i32("rescues").clone()
        rescues = torch.zeros((B,), dtype=torch.int32, device=dev)
        total_rescues = rescues_base.clone()
        finish_tick = torch.full((B,), -1, dtype=torch.int32, device=dev)
        done_step = torch.full((B,), -1, dtype=torch.int32, device=dev)
        done_outcome = torch.zeros((B,), dtype=torch.int32, device=dev)
        race_ms = self._read_env_1d_f32("race_ms").clone()
        eff_ms = torch.full((B,), 999999.0, dtype=torch.float32, device=dev)
        prog_m = self._read_env_1d_f32("route_dist").clone()
        speed_kmh = self._read_env_speed_kmh().clone()
        ps2_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)
        rdown_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)

        ended0 = self._read_env_1d_i32("ended")
        if deactivate_done:
            pre_ended = (active_cur != 0) & (ended0 != 0)
            if bool(pre_ended.any().item()):
                done_step = torch.where(pre_ended, zeros_i32, done_step)
                done_outcome = torch.where(pre_ended, ended0, done_outcome)
                pre_fin = pre_ended & (ended0 == 1)
                finish_tick = torch.where(
                    pre_fin, torch.full((B,), int(base_tick), dtype=torch.int32, device=dev), finish_tick
                )
                eff_ms = torch.where(pre_fin, race_ms, eff_ms)
                active_cur = torch.where(pre_ended, zeros_i32, active_cur)

        dt_ms = self.decision_dt_ms
        dispatched = 0
        stopped_early = False

        for s in range(T):
            step_active_b = active_cur != 0
            if not bool(step_active_b.any().item()):
                if early_stop:
                    stopped_early = True
                    break
                dispatched += 1
                continue

            wk_s = wk_tm[s].to(dtype=torch.int32).contiguous()
            spd_before = self._read_env_speed_kmh().clone()
            prev_prog = self._read_env_1d_f32("route_dist").clone()

            rd_b = ((wk_s[:, 2] == 2) | (wk_s[:, 3] == 2)) & step_active_b
            rdown_ticks = rdown_ticks + rd_b.to(dtype=torch.int32)

            if audit_airborne:
                grounded_4w = self._read_env_grounded_4w()
                air_active = (~grounded_4w) & step_active_b
                if bool(air_active.any().item()):
                    hk = getattr(self._base_env, "held_keys", None)
                    if isinstance(hk, torch.Tensor) and hk.ndim == 2 and int(hk.shape[1]) >= 7:
                        prev_h5 = hk[:B, 5] != 0
                        prev_h6 = hk[:B, 6] != 0
                    else:
                        prev_h5 = torch.zeros((B,), dtype=torch.bool, device=dev)
                        prev_h6 = torch.zeros((B,), dtype=torch.bool, device=dev)
                    b50_pos = self._read_env_b50() > 0.0
                    v0, v5, v6 = wk_s[:, 0], wk_s[:, 5], wk_s[:, 6]
                    nitro_start = (v5 == 2) | (v5 == 3) | ((v5 == 1) & (~prev_h5))
                    exceed_start = (v6 == 2) | (v6 == 3) | ((v6 == 1) & (~prev_h6))
                    sboost_start = (v0 == 2) & b50_pos
                    airborne_starts = airborne_starts + (
                        air_active & (nitro_start | exceed_start | sboost_start)
                    ).to(dtype=torch.int32)

            self.vec_env.step_want_keys(
                wk_s, copy=False, solver_fast=bool(run_fast_tail), active_mask=active_cur.clone()
            )
            dispatched += 1

            cur_prog = self._read_env_1d_f32("route_dist")
            cur_spd = self._read_env_speed_kmh()
            cur_ps = self._read_env_ps()
            cur_rms = self._read_env_1d_f32("race_ms")

            prog_m = torch.where(step_active_b, cur_prog, prog_m)
            speed_kmh = torch.where(step_active_b, cur_spd, speed_kmh)
            race_ms = torch.where(step_active_b, cur_rms, race_ms)
            ps2_ticks = ps2_ticks + ((cur_ps == 2.0) & step_active_b).to(dtype=torch.int32)

            wall_hit = self._read_env_wall_hit() & step_active_b
            wall_hits = wall_hits + wall_hit.to(dtype=torch.int32)
            wdrop = torch.where(wall_hit, (spd_before - cur_spd).clamp_min(0.0), zeros_f32)
            max_wall_drop_kmh = torch.maximum(max_wall_drop_kmh, wdrop)
            heavy_slams = heavy_slams + (wall_hit & (wdrop > heavy_wall_slam_kmh)).to(dtype=torch.int32)

            cur_resc = self._read_env_1d_i32("rescues")
            total_rescues = torch.maximum(
                total_rescues, torch.where(step_active_b, cur_resc, total_rescues)
            )
            delta_resc = (cur_resc - rescues_base).clamp_min(0)
            rescues = torch.maximum(rescues, torch.where(step_active_b, delta_resc, rescues))

            local_1b = s + 1
            global_1b = base_tick + local_1b
            ended_now = self._read_env_1d_i32("ended")
            just_ended = step_active_b & (ended_now != 0) & (done_step < 0)
            if bool(just_ended.any().item()):
                local_t = torch.full((B,), local_1b, dtype=torch.int32, device=dev)
                global_t = torch.full((B,), global_1b, dtype=torch.int32, device=dev)
                done_step = torch.where(just_ended, local_t, done_step)
                done_outcome = torch.where(just_ended, ended_now, done_outcome)
                just_fin = just_ended & (ended_now == 1)
                finish_tick = torch.where(just_fin, global_t, finish_tick)
                dp = (cur_prog - prev_prog).clamp_min(1e-6)
                over = (
                    (cur_prog - finish_line_prog).clamp_min(0.0)
                    if finish_line_prog > 0.0
                    else zeros_f32
                )
                frac = (over / dp).clamp_max(1.0)
                em = cur_rms - dt_ms * frac
                eff_ms = torch.where(just_fin, em, eff_ms)
                if deactivate_done:
                    active_cur = torch.where(just_ended, zeros_i32, active_cur)

            budget_failed = torch.zeros((B,), dtype=torch.bool, device=dev)
            if max_wall_hits >= 0:
                budget_failed = budget_failed | (wall_hits > max_wall_hits)
            if max_rescues >= 0:
                budget_failed = budget_failed | (rescues > max_rescues)
            if max_airborne_starts >= 0:
                budget_failed = budget_failed | (airborne_starts > max_airborne_starts)
            budget_failed = budget_failed & step_active_b

            if bool(budget_failed.any().item()):
                just_bf = budget_failed & (done_step < 0)
                done_step = torch.where(
                    just_bf, torch.full((B,), local_1b, dtype=torch.int32, device=dev), done_step
                )
                done_outcome = torch.where(
                    just_bf, torch.full((B,), -1, dtype=torch.int32, device=dev), done_outcome
                )
                if deactivate_on_fail:
                    active_cur = torch.where(budget_failed, zeros_i32, active_cur)

            chunk_index = (s + 1 + max(1, chunk_k) - 1) // max(1, chunk_k)
            interval_check = early_stop_check_interval == 1 or (
                early_stop_check_interval > 1
                and (s + 1) % max(1, chunk_k) == 0
                and chunk_index % early_stop_check_interval == 0
            )
            if early_stop and interval_check and (s + 1 < T) and not bool((active_cur != 0).any().item()):
                stopped_early = True
                break

        if T <= 0:
            steps_executed = 0
        elif (early_stop or stopped_early) and not bool((active_cur != 0).any().item()):
            md = int(done_step.max().item()) if B > 0 else 0
            steps_executed = max(0, min(T, md))
        else:
            steps_executed = T

        if capture_out_bank is not None:
            self.snapshot_bank.save(
                bank=capture_out_bank, env_indices=None, bank_indices=capture_bank_indices
            )

        return self._build_fallback_dict(
            airborne_starts=airborne_starts,
            wall_hits=wall_hits,
            heavy_slams=heavy_slams,
            max_wall_drop_kmh=max_wall_drop_kmh,
            rescues=rescues,
            total_rescues=total_rescues,
            finish_tick=finish_tick,
            done_step=done_step,
            done_outcome=done_outcome,
            race_ms=race_ms,
            eff_ms=eff_ms,
            prog_m=prog_m,
            speed_kmh=speed_kmh,
            ps2_ticks=ps2_ticks,
            rdown_ticks=rdown_ticks,
            active_cur=active_cur,
            steps_executed=steps_executed,
            graph_ticks_dispatched=dispatched,
            recorded_wk=None,
        )

    def _rollout_macro_fallback(
        self,
        mcfg_t: torch.Tensor,
        seg_list: list[int],
        *,
        active_mask: torch.Tensor | None,
        restore_bank: torch.Tensor | None,
        parent_indices: Any,
        capture_stage_bank: torch.Tensor | None,
        capture_out_bank: torch.Tensor | None,
        seed_wk_k: torch.Tensor | None,
        seed_shift: torch.Tensor | None,
        record_wk: bool,
        reset_rdown_state: bool,
        base_tick: int,
        base_seg_step: int,
        finish_line_prog: float,
        heavy_wall_slam_kmh: float,
        max_wall_hits: int,
        max_rescues: int,
        deactivate_done: bool,
        deactivate_on_fail: bool,
        early_stop: bool,
        early_stop_check_interval: int,
        chunk_k: int,
        run_fast_tail: bool,
    ) -> dict[str, Any]:
        B = self.envs
        dev = self.device
        n_segs = len(seg_list)
        mcfg_3d = mcfg_t.unsqueeze(0).expand(n_segs, B, 10) if mcfg_t.ndim == 2 else mcfg_t

        if restore_bank is not None:
            self.snapshot_bank.restore(restore_bank, src_indices=parent_indices, dst_indices=None)

        if reset_rdown_state:
            rst_fn = getattr(self.vec_env, "reset_macro_state", None)
            if callable(rst_fn):
                rst_fn()
            else:
                if isinstance(getattr(self._base_env, "macro_rdown_step", None), torch.Tensor):
                    self._base_env.macro_rdown_step.fill_(-100)
                if isinstance(getattr(self._base_env, "macro_rdown_dir", None), torch.Tensor):
                    self._base_env.macro_rdown_dir.zero_()

        zeros_i32 = torch.zeros((B,), dtype=torch.int32, device=dev)
        zeros_f32 = torch.zeros((B,), dtype=torch.float32, device=dev)
        active_cur = (
            (active_mask != 0).to(dtype=torch.int32)
            if active_mask is not None
            else torch.ones((B,), dtype=torch.int32, device=dev)
        )

        airborne_starts = torch.zeros((B,), dtype=torch.int32, device=dev)
        wall_hits = torch.zeros((B,), dtype=torch.int32, device=dev)
        heavy_slams = torch.zeros((B,), dtype=torch.int32, device=dev)
        max_wall_drop_kmh = torch.zeros((B,), dtype=torch.float32, device=dev)
        rescues_base = self._read_env_1d_i32("rescues").clone()
        rescues = torch.zeros((B,), dtype=torch.int32, device=dev)
        total_rescues = rescues_base.clone()
        finish_tick = torch.full((B,), -1, dtype=torch.int32, device=dev)
        done_step = torch.full((B,), -1, dtype=torch.int32, device=dev)
        done_outcome = torch.zeros((B,), dtype=torch.int32, device=dev)
        race_ms = self._read_env_1d_f32("race_ms").clone()
        eff_ms = torch.full((B,), 999999.0, dtype=torch.float32, device=dev)
        prog_m = self._read_env_1d_f32("route_dist").clone()
        speed_kmh = self._read_env_speed_kmh().clone()
        ps2_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)
        rdown_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)

        ended0 = self._read_env_1d_i32("ended")
        if deactivate_done:
            pre_ended = (active_cur != 0) & (ended0 != 0)
            if bool(pre_ended.any().item()):
                done_step = torch.where(pre_ended, zeros_i32, done_step)
                done_outcome = torch.where(pre_ended, ended0, done_outcome)
                pre_fin = pre_ended & (ended0 == 1)
                finish_tick = torch.where(
                    pre_fin, torch.full((B,), int(base_tick), dtype=torch.int32, device=dev), finish_tick
                )
                eff_ms = torch.where(pre_fin, race_ms, eff_ms)
                active_cur = torch.where(pre_ended, zeros_i32, active_cur)

        total_ticks = sum(seg_list)
        rec_buf = (
            torch.zeros((total_ticks, B, 7), dtype=torch.uint8, device=dev)
            if (record_wk and total_ticks > 0)
            else None
        )
        roll_macro_fn = getattr(self.vec_env, "rollout_macro", None) or getattr(
            self.vec_env, "rollout_macro_graph", None
        )
        if not callable(roll_macro_fn):
            raise RuntimeError("vec_env does not implement rollout_macro for fallback macro execution")

        dt_ms = self.decision_dt_ms
        tick_cursor = 0
        dispatched = 0
        stopped_early = False

        for si, k_seg in enumerate(seg_list):
            if k_seg > 0:
                step_active_b = active_cur != 0
                seg_rec = rec_buf[tick_cursor : tick_cursor + k_seg] if rec_buf is not None else False
                _, _, _, acc = roll_macro_fn(
                    mcfg_3d[si],
                    k_seg,
                    active_mask=active_cur.clone(),
                    start_tick=base_tick + tick_cursor,
                    seg_offset=base_seg_step + tick_cursor,
                    finish_line_prog=finish_line_prog if finish_line_prog > 0.0 else None,
                    seed_wk_k=seed_wk_k,
                    seed_shift=seed_shift,
                    record_wk_out=seg_rec,
                    reset_rdown_state=False,
                    solver_fast=run_fast_tail,
                    deactivate_done=deactivate_done,
                    return_accum=True,
                )
                wt = acc["wall_ticks"][:B].to(dtype=torch.int32)
                ps2 = acc["ps2_ticks"][:B].to(dtype=torch.int32)
                rd = acc["rdown_ticks"][:B].to(dtype=torch.int32)
                fd_step = acc["first_done_step"][:B].to(dtype=torch.int32)
                fd_out = acc["first_done_outcome"][:B].to(dtype=torch.int32)
                fd_rms = acc["first_done_race_ms"][:B].to(dtype=torch.float32)
                mw = acc["max_wdrop"][:B].to(dtype=torch.float32).clamp_min(0.0)
                fd_prog = acc["first_done_prog"][:B].to(dtype=torch.float32)
                fd_pprog = acc["first_done_prev_prog"][:B].to(dtype=torch.float32)

                wall_hits = wall_hits + torch.where(step_active_b, wt, zeros_i32)
                ps2_ticks = ps2_ticks + torch.where(step_active_b, ps2, zeros_i32)
                rdown_ticks = rdown_ticks + torch.where(step_active_b, rd, zeros_i32)
                seg_mw = torch.where(step_active_b, mw, zeros_f32)
                max_wall_drop_kmh = torch.maximum(max_wall_drop_kmh, seg_mw)
                heavy_slams = heavy_slams + (step_active_b & (seg_mw > heavy_wall_slam_kmh)).to(
                    dtype=torch.int32
                )

                cur_prog = self._read_env_1d_f32("route_dist")
                cur_spd = self._read_env_speed_kmh()
                cur_rms = self._read_env_1d_f32("race_ms")
                prog_m = torch.where(step_active_b, cur_prog, prog_m)
                speed_kmh = torch.where(step_active_b, cur_spd, speed_kmh)
                race_ms = torch.where(step_active_b, cur_rms, race_ms)

                cur_resc = self._read_env_1d_i32("rescues")
                total_rescues = torch.maximum(
                    total_rescues, torch.where(step_active_b, cur_resc, total_rescues)
                )
                delta_resc = (cur_resc - rescues_base).clamp_min(0)
                rescues = torch.maximum(rescues, torch.where(step_active_b, delta_resc, rescues))

                just_ended = step_active_b & (fd_step > 0) & (fd_step <= k_seg) & (done_step < 0)
                if bool(just_ended.any().item()):
                    local_s = fd_step + tick_cursor
                    done_step = torch.where(just_ended, local_s, done_step)
                    done_outcome = torch.where(just_ended, fd_out, done_outcome)
                    race_ms = torch.where(just_ended, fd_rms, race_ms)
                    just_fin = just_ended & (fd_out == 1)
                    finish_tick = torch.where(just_fin, local_s + base_tick, finish_tick)
                    dp = (fd_prog - fd_pprog).clamp_min(1e-6)
                    over = (
                        (fd_prog - finish_line_prog).clamp_min(0.0)
                        if finish_line_prog > 0.0
                        else zeros_f32
                    )
                    frac = (over / dp).clamp_max(1.0)
                    em = fd_rms - dt_ms * frac
                    eff_ms = torch.where(just_fin, em, eff_ms)
                    if deactivate_done:
                        active_cur = torch.where(just_ended, zeros_i32, active_cur)

                bf = torch.zeros((B,), dtype=torch.bool, device=dev)
                if max_wall_hits >= 0:
                    bf = bf | (wall_hits > max_wall_hits)
                if max_rescues >= 0:
                    bf = bf | (rescues > max_rescues)
                bf = bf & step_active_b
                if bool(bf.any().item()):
                    just_bf = bf & (done_step < 0)
                    done_step = torch.where(
                        just_bf,
                        torch.full((B,), tick_cursor + k_seg, dtype=torch.int32, device=dev),
                        done_step,
                    )
                    done_outcome = torch.where(
                        just_bf, torch.full((B,), -1, dtype=torch.int32, device=dev), done_outcome
                    )
                    if deactivate_on_fail:
                        active_cur = torch.where(bf, zeros_i32, active_cur)

                tick_cursor += k_seg
                dispatched += k_seg

            if si == 0 and capture_stage_bank is not None:
                self.snapshot_bank.save(bank=capture_stage_bank)

            chunk_index = (si + 1 + max(1, chunk_k) - 1) // max(1, chunk_k)
            interval_check = early_stop_check_interval == 1 or (
                early_stop_check_interval > 1
                and (si + 1) % max(1, chunk_k) == 0
                and chunk_index % early_stop_check_interval == 0
            )
            if early_stop and interval_check and (si + 1 < n_segs) and not bool((active_cur != 0).any().item()):
                stopped_early = True
                break

        if total_ticks <= 0:
            steps_executed = 0
        elif (early_stop or stopped_early) and not bool((active_cur != 0).any().item()):
            md = int(done_step.max().item()) if B > 0 else 0
            steps_executed = max(0, min(total_ticks, md))
        else:
            steps_executed = total_ticks

        if capture_out_bank is not None:
            self.snapshot_bank.save(bank=capture_out_bank)

        return self._build_fallback_dict(
            airborne_starts=airborne_starts,
            wall_hits=wall_hits,
            heavy_slams=heavy_slams,
            max_wall_drop_kmh=max_wall_drop_kmh,
            rescues=rescues,
            total_rescues=total_rescues,
            finish_tick=finish_tick,
            done_step=done_step,
            done_outcome=done_outcome,
            race_ms=race_ms,
            eff_ms=eff_ms,
            prog_m=prog_m,
            speed_kmh=speed_kmh,
            ps2_ticks=ps2_ticks,
            rdown_ticks=rdown_ticks,
            active_cur=active_cur,
            steps_executed=steps_executed,
            graph_ticks_dispatched=dispatched,
            recorded_wk=rec_buf,
        )

    @staticmethod
    def _build_fallback_dict(
        *,
        airborne_starts: torch.Tensor,
        wall_hits: torch.Tensor,
        heavy_slams: torch.Tensor,
        max_wall_drop_kmh: torch.Tensor,
        rescues: torch.Tensor,
        total_rescues: torch.Tensor,
        finish_tick: torch.Tensor,
        done_step: torch.Tensor,
        done_outcome: torch.Tensor,
        race_ms: torch.Tensor,
        eff_ms: torch.Tensor,
        prog_m: torch.Tensor,
        speed_kmh: torch.Tensor,
        ps2_ticks: torch.Tensor,
        rdown_ticks: torch.Tensor,
        active_cur: torch.Tensor,
        steps_executed: int,
        graph_ticks_dispatched: int,
        recorded_wk: torch.Tensor | None,
    ) -> dict[str, Any]:
        finished = done_outcome == 1
        failed = (done_outcome != 0) & (done_outcome != 1)
        clean = (airborne_starts == 0) & (wall_hits == 0) & (rescues == 0) & (~failed)
        out: dict[str, Any] = {
            "airborne_starts": airborne_starts,
            "wall_hits": wall_hits,
            "heavy_slams": heavy_slams,
            "max_wall_drop_kmh": max_wall_drop_kmh,
            "rescues": rescues,
            "total_rescues": total_rescues,
            "finish_tick": finish_tick,
            "done_step": done_step,
            "done_outcome": done_outcome,
            "finished": finished,
            "failed": failed,
            "clean": clean,
            "race_ms": race_ms,
            "eff_ms": eff_ms,
            "prog_m": prog_m,
            "speed_kmh": speed_kmh,
            "ps2_ticks": ps2_ticks,
            "rdown_ticks": rdown_ticks,
            "active_mask_out": active_cur,
            "steps_executed": int(steps_executed),
            "graph_ticks_dispatched": int(graph_ticks_dispatched),
        }
        if recorded_wk is not None:
            out["recorded_wk"] = recorded_wk
        return out


__all__ = [
    "CudaSearchOrchestrator",
    "SnapshotBank",
    "discover_env_snapshot_tensors",
    "resolve_env_finish_line_prog",
]
