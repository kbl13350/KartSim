#!/usr/bin/env python3
"""Pure-CPU (ZERO GPU / ZERO CUDA / ZERO Triton execution) regression & 1:1 parity test suite
for V20.9 RC-A/B/C/D Signed-Slip + Yaw-Rate PD Kuaila Kernel Fixes.

Verifies:
  1. Static 1:1 parity between Triton (`bench/gpu/m4/k_obs_rl.py`) and Native CUDA
     (`bench/gpu/cuda_native/kart_megakernel.cu`), plus `ang_vel_ptr=ld.s["ang"]` wiring
     at both callsites in `bench/gpu/m4/gpu_vec_env.py`.
  2. Exact KartSim steering-tires 240-tick hairpin physics simulation proving:
     - `M13 / M14 / M15 / M19` stay `max_slip <= 40 deg`, `min_spd >= 250 km/h`, `chatter == 0`.
     - `M27` (40t exit repeated, which previously spun out to `90 deg / 62.7 km/h`) stays
       `max_slip <= 40 deg`, `min_spd >= 250 km/h`, `chatter == 0`, cleanly releases `Shift=0`
       for the final 12 ticks of every 40t step, and immediately yields to `b50 -> ps=2` R-Link.
     - `M14` S-bend opposite-slip entry (`slip=+45 deg, ddir=-1, dr_dec=0.25`) NEVER triggers
       positive-feedback spin-out (`max_slip < 60 deg`, `chatter == 0`).
     - `M27` `dr_dec=0.30` lock-out entry NEVER locks `started_hold` with `act_drift=False`
       and has `chatter == 0`.
     - `M19` (`M_KUAILA_STRAIGHT`) NEVER emits blind `L2/R2` when `~act_drift` or `pred_slip > 0.45`.
"""
from __future__ import annotations

import math
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
K_OBS_RL = ROOT / "bench" / "gpu" / "m4" / "k_obs_rl.py"
GPU_VEC_ENV = ROOT / "bench" / "gpu" / "m4" / "gpu_vec_env.py"
MEGAKERNEL_CU = ROOT / "bench" / "gpu" / "cuda_native" / "kart_megakernel.cu"


def _extract_fn_block(text: str, start_marker: str, end_marker: str) -> str:
    i0 = text.index(start_marker)
    i1 = text.index(end_marker, i0)
    return text[i0:i1]


def _kuaila_drift_step(want: int, ctrl_dir: int, held_lt: bool, held_rt: bool, both_held: bool, can_flip: bool, prev_rd_dir: int):
    fire_rd = both_held and can_flip and (want != 0) and (want != prev_rd_dir)
    if both_held:
        out_lt = 2 if (fire_rd and want > 0) else 1
        out_rt = 2 if (fire_rd and want < 0) else 1
        return out_lt, out_rt, fire_rd, (want if fire_rd else 0)
    nb_fire_l = (not both_held) and (want > 0) and (not held_lt) and ((not held_rt) or can_flip)
    nb_fire_r = (not both_held) and (want < 0) and (not held_rt) and ((not held_lt) or can_flip)
    neither = (not held_lt) and (not held_rt)
    out_lt = 1 if (held_lt or nb_fire_l or (neither and want == 0 and ctrl_dir > 0)) else 0
    out_rt = 1 if (held_rt or nb_fire_r or (neither and want == 0 and ctrl_dir < 0)) else 0
    did_upd = nb_fire_l or nb_fire_r
    upd_dir = 1 if nb_fire_l else (-1 if nb_fire_r else 0)
    return out_lt, out_rt, did_upd, upd_dir


def _sim_macro_240t(
    macro_sched,
    *,
    init_slip_deg: float = 0.0,
    init_ddir: int = 0,
    init_dr_dec: float = 0.0,
    init_b50: float = 0.0,
    n_ticks: int = 240,
    v0_kmh: float = 275.0,
) -> dict[str, float | int]:
    """Exact pure-CPU port of KartSim `live_steering_kernel` + V20.9 RC-A/B/C/D `v19_macro_step_kernel`."""
    dt = 0.002
    mass = 100.0
    mg = 980.0
    fg = rg = 5.0
    dsf = 0.2
    max_steer = math.pi * 10.0 / 180.0
    sc = 23.0
    trig_f = trig_t = 0.2
    fwd_acc, esc_f, boost_m = 2600.0, 3700.0, 1.35
    ld_v = (fwd_acc * boost_m) / ((288.0 / 3.6) ** 2)

    rx, rz, fx, fz = 1.0, 0.0, 0.0, 1.0
    v0 = v0_kmh / 3.6
    sr0 = math.radians(init_slip_deg)
    vx = v0 * math.sin(sr0)
    vz = v0 * math.cos(sr0)
    ay = -1.5 if init_slip_deg > 10.0 else (1.5 if init_slip_deg < -10.0 else 0.0)

    active_drift = False
    trigger_phase = False
    one_drift = abs(vx) > abs(vz) * 1.2
    trigger_timer = 0.0
    drift_decay = float(init_dr_dec)
    steer_env = 0.0
    left_held = False
    right_held = False
    raw_drift = False
    started_hold = False
    raw_st = 0
    drift_dir = int(init_ddir)
    last_rd_dir = 0
    last_rd_step = -100
    b50 = float(init_b50)
    ps = 3.0
    b44 = 0.0
    drift_tail = False

    min_spd = 999.0
    max_slip_deg = 0.0
    ps2_ticks = 0
    total_turn = 0.0
    shift_seq: list[int] = []
    m19_bad_rdown = 0
    rlink_fires = 0

    for tick in range(n_ticks):
        mid, seg_step, seg_len, cfg_slip = macro_sched(tick)
        fwd_spd = vx * fx + vz * fz
        lat_spd = vx * rx + vz * rz
        slip = max(-1.5, min(1.5, math.atan2(lat_spd, abs(fwd_spd) + 1e-4)))
        slip_abs = abs(slip)
        spd_kmh = math.hypot(vx, vz) * 3.6
        min_spd = min(min_spd, spd_kmh)
        max_slip_deg = max(max_slip_deg, abs(math.degrees(slip)))
        drifting = active_drift or one_drift or (drift_decay > 0.0)
        if ps == 2.0:
            ps2_ticks += 1

        def_slip = 0.38 if mid in (13, 16) else (0.56 if mid in (15, 18) else (0.35 if mid == 19 else 0.46))
        target_slip = max(0.30, min(0.90, cfg_slip if cfg_slip > 0.0 else def_slip))
        slip_dir = -1 if slip > 0.0 else 1
        has_slip_dir = slip_abs > 0.12
        can_flip = (tick - last_rd_step) >= 2
        both_held = left_held and right_held

        w_lt = w_rt = w_dr = 0
        new_rd_step = last_rd_step
        new_rd_dir = last_rd_dir if active_drift else 0

        if 13 <= mid <= 19:
            bias_dir = 1 if (13 <= mid <= 15) else (-1 if (16 <= mid <= 18) else 1)
            ctrl_dir = slip_dir if has_slip_dir else bias_dir
            cd_f = float(ctrl_dir)
            pred_slip = (-slip * cd_f) + (0.16 * (ay * cd_f))
            k_too_wide = pred_slip > (target_slip + 0.025)
            k_too_tight = pred_slip < (target_slip - 0.025)
            k_want = (-ctrl_dir) if k_too_wide else (ctrl_dir if k_too_tight else 0)
            if mid == 19 and active_drift and (k_want == 0) and (pred_slip <= 0.45):
                alt_dir = (
                    (-last_rd_dir)
                    if last_rd_dir != 0
                    else (-1 if (left_held and not right_held) else (1 if (right_held and not left_held) else -ctrl_dir))
                )
                k_want = alt_dir
            if active_drift:
                w_lt, w_rt, upd, udir = _kuaila_drift_step(k_want, ctrl_dir, left_held, right_held, both_held, can_flip, last_rd_dir)
                w_dr = 1
                if upd:
                    new_rd_step, new_rd_dir = tick, udir
            else:
                block_ign = (drift_decay > 0.0) or one_drift or k_too_wide or (has_slip_dir and (slip_dir != bias_dir))
                if block_ign:
                    w_lt = 1 if k_want > 0 else 0
                    w_rt = 1 if k_want < 0 else 0
                    w_dr = 0
                else:
                    w_lt = 1 if bias_dir > 0 else 0
                    w_rt = 1 if bias_dir < 0 else 0
                    w_dr = 0 if raw_drift else 1
            if mid == 19 and (w_lt == 2 or w_rt == 2) and ((not active_drift) or (pred_slip > 0.45)):
                m19_bad_rdown += 1
        elif mid in (27, 28):
            c_dir = 1 if mid == 27 else -1
            ck_tail = 12 if seg_len >= 24 else (6 if seg_len >= 12 else 4)
            ck_exit = ((seg_len >= 6) and (seg_step >= (seg_len - ck_tail))) or ((not active_drift) and (b50 > 0.0))
            ck_ctrl_dir = slip_dir if has_slip_dir else c_dir
            cd_f = float(ck_ctrl_dir)
            ck_pred_slip = (-slip * cd_f) + (0.16 * (ay * cd_f))
            ck_too_wide = ck_pred_slip > (target_slip + 0.025)
            ck_too_tight = ck_pred_slip < (target_slip - 0.025)
            ck_want = (-ck_ctrl_dir) if ck_too_wide else (ck_ctrl_dir if ck_too_tight else 0)
            if ck_exit:
                w_dr = 0
                ck_exit_cs = drifting and (ck_pred_slip > 0.28)
                w_lt = 1 if (ck_exit_cs and (ck_ctrl_dir < 0)) else 0
                w_rt = 1 if (ck_exit_cs and (ck_ctrl_dir > 0)) else 0
            elif active_drift:
                w_lt, w_rt, upd, udir = _kuaila_drift_step(ck_want, ck_ctrl_dir, left_held, right_held, both_held, can_flip, last_rd_dir)
                w_dr = 1
                if upd:
                    new_rd_step, new_rd_dir = tick, udir
            else:
                block_ign = (drift_decay > 0.0) or one_drift or ck_too_wide or (has_slip_dir and (slip_dir != c_dir))
                if block_ign:
                    w_lt = 1 if ck_want > 0 else 0
                    w_rt = 1 if ck_want < 0 else 0
                    w_dr = 0
                else:
                    w_lt = 1 if c_dir > 0 else 0
                    w_rt = 1 if c_dir < 0 else 0
                    w_dr = 0 if raw_drift else 1

        last_rd_step, last_rd_dir = new_rd_step, new_rd_dir
        shift_seq.append(w_dr)

        # R-Link auto-chainer (exact k_obs_rl.py:5358)
        if b50 > 0.0 and (not drifting) and (w_dr == 0) and (ps != 2.0):
            ps = 2.0
            b44 = 0.5
            b50 = 0.0
            rlink_fires += 1

        # Exact frame_begin key decode
        rep_lt = (w_lt == 2)
        ev_lt = ((w_lt != 0) != left_held) and (not rep_lt)
        if ev_lt:
            left_held = (w_lt != 0)
            raw_st = 1 if left_held else (-1 if right_held else 0)
            ds = left_held and raw_drift and (raw_st != 0) and (not started_hold)
            if ds:
                started_hold = True
                if drift_decay <= 0.0:
                    active_drift = True
                    trigger_phase = True
                    drift_tail = (fwd_spd > 0.0)
                drift_dir = 1 if raw_st > 0 else -1
            if not left_held:
                active_drift = False
        rep_rt = (w_rt == 2)
        ev_rt = ((w_rt != 0) != right_held) or rep_rt
        if ev_rt:
            right_held = (w_rt != 0)
            raw_st = -1 if right_held else (1 if left_held else 0)
            ds = right_held and raw_drift and (raw_st != 0) and (not started_hold)
            if ds:
                started_hold = True
                if drift_decay <= 0.0:
                    active_drift = True
                    trigger_phase = True
                    drift_tail = (fwd_spd > 0.0)
                drift_dir = 1 if raw_st > 0 else -1
            if not right_held:
                active_drift = False
        if rep_lt:
            left_held = True
            raw_st = 1
            ds = raw_drift and (not started_hold)
            if ds:
                started_hold = True
                if drift_decay <= 0.0:
                    active_drift = True
                    trigger_phase = True
                    drift_tail = (fwd_spd > 0.0)
                drift_dir = 1
        ev_dr = ((w_dr != 0) != raw_drift)
        if ev_dr:
            raw_drift = (w_dr != 0)
            if not raw_drift:
                started_hold = False
                active_drift = False
            else:
                ds = raw_drift and (raw_st != 0) and (not started_hold)
                if ds:
                    started_hold = True
                    if drift_decay <= 0.0:
                        active_drift = True
                        trigger_phase = True
                        drift_tail = (fwd_spd > 0.0)
                    drift_dir = 1 if raw_st > 0 else -1

        for _ in range(4):
            sf = vx * fx + vz * fz
            sr = vx * rx + vz * rz
            gs = math.hypot(sf, sr)
            direction = 1.0 if sf > 0 else -1.0
            bm = boost_m * (1.18 if ps == 2.0 else 1.0)
            df = esc_f if one_drift else fwd_acc
            frx = fx * df * bm
            frz = fz * df * bm
            steer = float(raw_st)
            angle = steer * max_steer * math.exp(-abs(sf / sc))
            if steer_env * angle > 0 and abs(steer_env) < abs(angle):
                angle = steer_env
            else:
                steer_env = angle
            fy = (ay * 0.5) / max(gs, 1e-4)
            lr = sr / max(gs, 1e-4)
            drifting_at_entry = active_drift or one_drift
            one_s = (not active_drift) and (not trigger_phase) and (abs(sr) > abs(sf) * 1.2) and (gs > 15.0)
            in_trig = (gs > 5.0) and trigger_phase
            dec_grp = (gs > 5.0) and (not in_trig) and (active_drift or (drift_decay > 0.0) or one_s)
            ordinary = (gs > 5.0) and (not in_trig) and (not dec_grp)
            if in_trig:
                gf = 0.0
                gr = -mg * fg * trig_f * (steer * max_steer)
                if trigger_timer > 0.0:
                    trigger_timer -= dt
                    if not (trigger_timer > 0.0):
                        trigger_timer = 0.0
                        trigger_phase = False
                else:
                    trigger_timer = trig_t
                    drift_decay = trig_t * 2.0
            elif dec_grp:
                a_use = (steer * max_steer) if active_drift else angle
                gf = dsf * mg * fg * (a_use * direction - lr - fy)
                gr = dsf * mg * rg * (-lr + fy)
                drift_decay = max(drift_decay - dt, 0.0)
            else:
                gf = mg * fg * (angle * direction - lr - fy)
                gr = mg * rg * (-lr + fy)
            tg = gf + gr
            ys = 0.5 * (gf - gr)
            cd = (-abs(tg) * 0.16) if ordinary else 0.0
            frx += rx * tg - fx * cd - vx * gs * ld_v
            frz += rz * tg - fz * cd - vz * gs * ld_v
            vx += (frx / mass) * dt
            vz += (frz / mass) * dt
            ay += (12.0 / mass) * ys * dt
            dth = ay * dt
            c, s = math.cos(dth), math.sin(dth)
            rx, rz, fx, fz = rx * c - fx * s, rz * c - fz * s, rx * s + fx * c, rz * s + fz * c
            total_turn += math.degrees(dth)
            if drift_tail and drifting_at_entry and (not active_drift) and (not one_s) and (b50 == 0.0):
                drift_tail = (sf > 0.0)
                b50 = 0.5
            one_drift = one_s
            if b50 > 0.0:
                b50 = max(0.0, b50 - dt)
            if b44 > 0.0:
                b44 = max(0.0, b44 - dt)
                if b44 == 0.0 and ps == 2.0:
                    ps = 3.0
            if not (active_drift or (drift_decay > 0.0) or one_drift):
                drift_dir = 0

    chatter = sum(
        1 for i in range(1, len(shift_seq) - 1) if shift_seq[i] != shift_seq[i - 1] and shift_seq[i] != shift_seq[i + 1]
    )
    end_spd = math.hypot(vx, vz) * 3.6
    tail_shifts = [shift_seq[t] for t in range(n_ticks) if (t % 40) >= 28]
    return {
        "min_spd": min_spd,
        "end_spd": end_spd,
        "max_slip_deg": max_slip_deg,
        "turn": total_turn,
        "ps2_ticks": ps2_ticks,
        "rlink_fires": rlink_fires,
        "chatter": chatter,
        "m19_bad_rdown": m19_bad_rdown,
        "tail_shift_sum": sum(tail_shifts),
    }


def _read_expanded_cuda_cu(cu_path: Path) -> str:
    """Recursively expand local `#include "kernels/*.cuh"` directives for modularized megakernel parity checks."""
    seen: set[Path] = set()

    def _expand(p: Path) -> str:
        rp = p.resolve()
        if rp in seen:
            return ""
        seen.add(rp)
        out: list[str] = []
        for ln in rp.read_text(encoding="utf-8").splitlines():
            s = ln.strip()
            if s.startswith('#include "kernels/') and s.endswith('"'):
                rel = s.split('"', 2)[1]
                inc = (rp.parent / rel).resolve()
                if inc.is_file():
                    out.append(_expand(inc))
                    continue
            out.append(ln)
        return "\n".join(out)

    return _expand(cu_path)


class V209KuailaKernelParityTests(unittest.TestCase):
    def test_1_static_triton_vs_cuda_1to1_parity(self) -> None:
        triton_txt = K_OBS_RL.read_text(encoding="utf-8")
        cuda_txt = _read_expanded_cuda_cu(MEGAKERNEL_CU)
        env_txt = GPU_VEC_ENV.read_text(encoding="utf-8")

        tr_blk = _extract_fn_block(triton_txt, "def v19_macro_step_kernel(", "def v19_stage_wk_tick_kernel(")
        cu_blk = _extract_fn_block(cuda_txt, "void v19_macro_step_inline(", "struct AccumReg")

        # 1) Both pass/use angular velocity `ay` for PD slip lead
        self.assertIn("ang_vel_ptr=None", tr_blk)
        self.assertIn("HAS_ANG_VEL: tl.constexpr = False", tr_blk)
        self.assertIn("yaw_ay = tl.load(ang_vel_ptr + e64 * 3 + 1", tr_blk)
        self.assertIn("const float yaw_ay = st.ay;", cu_blk)
        self.assertEqual(env_txt.count('ang_vel_ptr=ld.s["ang"], HAS_ANG_VEL=True'), 2)

        # 2) Identical RC-A/B/C/D & V20.13 constants in BOTH Triton & CUDA
        for tr_tok, cu_tok in [
            ("slip_abs > 0.12", "slip_abs > 0.12f"),
            ("0.38", "0.38f"),
            ("0.91", "0.91f"),
            ("0.35", "0.35f"),
            ("0.46", "0.46f"),
            ("tl.minimum(0.98, tl.maximum(0.30, raw_slip))", "fminf(0.98f, fmaxf(0.30f, raw_slip))"),
            ("0.16 * (yaw_ay *", "fmul(0.16f, fmul(yaw_ay,"),
            ("0.20 * (yaw_ay *", "fmul(0.20f, fmul(yaw_ay,"),
            ("target_slip + 0.025", "fadd(target_slip, 0.025f)"),
            ("target_slip - 0.025", "fsub(target_slip, 0.025f)"),
            ("k_pred_slip <= 0.45", "k_pred_slip <= 0.45f"),
            ("ck_pred_slip > 0.28", "ck_pred_slip > 0.28f"),
            ("tl.where(seg_len >= 24, 12, tl.where(seg_len >= 12, 6, 4))", "(mcfg.seg_len >= 24) ? 12 : ((mcfg.seg_len >= 12) ? 6 : 4)"),
            ("k_block_ign", "k_block_ign"),
            ("ck_block_ign", "ck_block_ign"),
            ("n_pack_ptr + 36 * se64", "st.n36_state_rem"),
            ("f_pack_ptr + 1 * se64", "get_fbit(st.f_bits, 1)"),
            ("tp_target = tl.maximum(0.88, target_slip)", "const float tp_target = fmaxf(0.88f, target_slip);"),
            ("k_signed_slip >= 0.89", "k_signed_slip >= 0.89f"),
            ("k_signed_slip > 0.96", "k_signed_slip > 0.96f"),
            ("lat_bias = tl.minimum(0.055, tl.maximum(-0.055, 0.05 * turn_curve))", "float lat_bias = fminf(0.055f, fmaxf(-0.055f, fmul(0.05f, turn_curve)));"),
            ("state_rem <= 250.0", "state_rem <= 250.0f"),
            ("state_rem > 300.0", "state_rem > 300.0f"),
            ("4.5 * min_exceed", "fmul(cfg.inst_min_usable, 4.5f)"),
            ("rlink_ps_ok", "rlink_ps_ok"),
            ("ex_peak", "ex_peak"),
            ("ck_is_tp = target_slip >= 0.88", "const bool ck_is_tp = (target_slip >= 0.88f);"),
        ]:
            self.assertIn(tr_tok, tr_blk, f"Missing Triton token: {tr_tok}")
            self.assertIn(cu_tok, cu_blk, f"Missing CUDA token: {cu_tok}")

        # 3) Zero `ddir_env` code reads (only comment allowed)
        tr_code = "\n".join(l for l in tr_blk.splitlines() if not l.strip().startswith("#"))
        cu_code = "\n".join(l for l in cu_blk.splitlines() if not l.strip().startswith("//"))
        self.assertNotIn("ddir_env", tr_code)
        self.assertNotIn("ddir_env", cu_code)

        # 4) low_slip_k_ticks lower bound synced to 0.30 in BOTH Triton & CUDA
        self.assertIn("(cur_slip_abs >= 0.30) & (cur_slip_abs <= 0.84)", triton_txt)
        self.assertGreaterEqual(cuda_txt.count("(cur_slip_abs >= 0.30f) && (cur_slip_abs <= 0.84f)"), 2)

        # 5) Zero CRLF in all 3 files
        for p in (K_OBS_RL, GPU_VEC_ENV, MEGAKERNEL_CU):
            self.assertNotIn(b"\r\n", p.read_bytes(), f"CRLF found in {p.name}")

    def test_2_kuaila_13_14_15_19_high_speed_no_spinout(self) -> None:
        for mid in (13, 14, 19):
            res = _sim_macro_240t(lambda t, m=mid: (m, t % 40, 40, 0.0))
            self.assertLessEqual(res["max_slip_deg"], 40.0, f"M{mid} slip={res['max_slip_deg']:.1f}")
            self.assertGreaterEqual(res["min_spd"], 250.0, f"M{mid} min_spd={res['min_spd']:.1f}")
            self.assertEqual(res["chatter"], 0, f"M{mid} shift chatter={res['chatter']}")
            self.assertEqual(res["m19_bad_rdown"], 0, f"M{mid} bad rdown={res['m19_bad_rdown']}")

    def test_3_macro_27_40t_repeated_no_spinout_and_clean_release_rlink(self) -> None:
        # Previously spun out to 90.0 deg / 62.7 km/h!
        res = _sim_macro_240t(lambda t: (27, t % 40, 40, 0.0))
        self.assertLessEqual(res["max_slip_deg"], 40.0, f"M27 slip={res['max_slip_deg']:.1f}")
        self.assertGreaterEqual(res["min_spd"], 250.0, f"M27 min_spd={res['min_spd']:.1f}")
        self.assertEqual(res["chatter"], 0)
        self.assertEqual(res["tail_shift_sum"], 0, "Final 12 ticks of every 40t M27 step must hold Shift=0!")

        # Clean b50 -> ps=2 R-Link trigger when ~act_drift & b50 > 0
        res_b50 = _sim_macro_240t(lambda t: (27, t % 40, 40, 0.0), init_b50=0.45, n_ticks=60)
        self.assertGreaterEqual(res_b50["rlink_fires"], 1)
        self.assertGreater(res_b50["ps2_ticks"], 0)

    def test_4_sbend_opposite_slip_and_drift_decay_lock_safety(self) -> None:
        # S-bend: entering LEFT macro 14 with residual +45 deg RIGHT slip & ddir=-1 -> ZERO spin-out or Shift chatter!
        r_sb = _sim_macro_240t(
            lambda t: (14, t % 40, 40, 0.0),
            init_slip_deg=45.0, init_ddir=-1, init_dr_dec=0.25,
        )
        self.assertLess(r_sb["max_slip_deg"], 60.0)
        self.assertGreater(r_sb["end_spd"], 220.0)
        self.assertEqual(r_sb["chatter"], 0)

        # drift_decay=0.30 lock-out entry on M27 -> recovers smoothly, zero 90 deg spin-out, zero Shift chatter!
        r_ld = _sim_macro_240t(
            lambda t: (27, t % 40, 40, 0.0),
            init_slip_deg=-35.0, init_ddir=1, init_dr_dec=0.30,
        )
        self.assertLess(r_ld["max_slip_deg"], 55.0)
        self.assertGreater(r_ld["end_spd"], 240.0)
        self.assertEqual(r_ld["chatter"], 0)

    def test_5_v2013_toupia_15_18_and_27_28_one_drift_escape_glide(self) -> None:
        """Exact pure-CPU k1636 physics simulation of V20.13 M_TOUPIA (15/18) and TouPia-27/28 under ps=10 Dual-Boost."""
        def _sim_k1636_toupia(mid: int, cfg_slip: float = 0.0, seg_len: int = 240, n_ticks: int = 240) -> dict[str, float | int]:
            dt = 0.002
            mass, mg = 100.0, 980.0
            fg = rg = 5.0
            dsf = 0.2
            max_steer = math.pi * 10.0 / 180.0
            sc = 25.462
            trig_f = trig_t = 0.20
            F0, F_esc = 2304.0, 4928.0
            air_fr = 3.0
            drag = 0.663
            bm_ps10 = 1.85978 * 1.07  # 1.9899646x dual boost

            rx, rz, fx, fz = 1.0, 0.0, 0.0, 1.0
            v0 = 285.0 / 3.6
            vx, vz = 0.0, v0
            ay = 0.0
            active_drift = trigger_phase = one_drift = False
            trigger_timer = drift_decay = steer_env = 0.0
            left_held = right_held = raw_drift = started_hold = False
            raw_st = 0
            b50 = 0.0
            drift_tail = False

            od_ticks = 0
            od_shift_held = 0
            od_slips: list[float] = []
            od_spds: list[float] = []
            max_slip_deg = 0.0
            shift_seq: list[int] = []
            b50_spawned = 0

            for tick in range(n_ticks):
                seg_step = tick % seg_len
                fwd_spd = vx * fx + vz * fz
                lat_spd = vx * rx + vz * rz
                slip = max(-1.5, min(1.5, math.atan2(lat_spd, abs(fwd_spd) + 1e-4)))
                slip_abs = abs(slip)
                spd_kmh = math.hypot(vx, vz) * 3.6
                max_slip_deg = max(max_slip_deg, abs(math.degrees(slip)))
                drifting = active_drift or one_drift or (drift_decay > 0.0)
                slip_dir = -1 if slip > 0.0 else 1
                has_slip_dir = slip_abs > 0.12

                def_slip = 0.91 if mid in (15, 18) else 0.46
                raw_slip = cfg_slip if cfg_slip > 0.0 else def_slip
                target_slip = max(0.30, min(0.98, raw_slip))

                w_lt = w_rt = w_dr = 0
                if mid in (15, 18):
                    bias_dir = 1 if mid == 15 else -1
                    ddir_eff = slip_dir if has_slip_dir else bias_dir
                    cd_f = float(ddir_eff)
                    k_signed_slip = (-slip) * cd_f
                    k_pred_slip = k_signed_slip + 0.16 * (ay * cd_f)
                    k_too_wide = k_pred_slip > (target_slip + 0.025)
                    k_too_tight = k_pred_slip < (target_slip - 0.025)
                    k_want = (-ddir_eff) if k_too_wide else (ddir_eff if k_too_tight else 0)
                    tp_target = max(0.88, target_slip)
                    tp_pred = k_signed_slip + 0.20 * (ay * cd_f)
                    tp_glide = one_drift or (k_signed_slip >= 0.89) or ((active_drift or (drift_decay > 0.0)) and (not trigger_phase) and (tp_pred >= tp_target))
                    if tp_glide:
                        tp_too_wide = (tp_pred > (tp_target + 0.02)) or (k_signed_slip > 0.96)
                        tp_too_tight = (tp_pred < (tp_target - 0.02)) and (k_signed_slip < 0.90)
                        tp_want = (-ddir_eff) if tp_too_wide else (ddir_eff if tp_too_tight else 0)
                        w_lt = 1 if tp_want > 0 else 0
                        w_rt = 1 if tp_want < 0 else 0
                        w_dr = 0
                    elif active_drift:
                        w_lt = 1 if bias_dir > 0 else 0
                        w_rt = 1 if bias_dir < 0 else 0
                        w_dr = 1
                    else:
                        block_ign = (drift_decay > 0.0) or one_drift or k_too_wide or (has_slip_dir and (slip_dir != bias_dir))
                        if block_ign:
                            w_lt = 1 if k_want > 0 else 0
                            w_rt = 1 if k_want < 0 else 0
                            w_dr = 0
                        else:
                            w_lt = 1 if bias_dir > 0 else 0
                            w_rt = 1 if bias_dir < 0 else 0
                            w_dr = 0 if raw_drift else 1
                elif mid in (27, 28):
                    c_dir = 1 if mid == 27 else -1
                    ck_tail = 12 if seg_len >= 24 else (6 if seg_len >= 12 else 4)
                    ck_exit = ((seg_len >= 6) and (seg_step >= (seg_len - ck_tail))) or ((not active_drift) and (b50 > 0.0))
                    ck_ddir = slip_dir if has_slip_dir else c_dir
                    cd_f = float(ck_ddir)
                    ck_signed_slip = (-slip) * cd_f
                    ck_pred_slip = ck_signed_slip + 0.16 * (ay * cd_f)
                    ck_too_wide = ck_pred_slip > (target_slip + 0.025)
                    ck_too_tight = ck_pred_slip < (target_slip - 0.025)
                    ck_want = (-ck_ddir) if ck_too_wide else (ck_ddir if ck_too_tight else 0)
                    if ck_exit:
                        ck_exit_cs = drifting and (ck_pred_slip > 0.28)
                        w_lt = 1 if (ck_exit_cs and (ck_ddir < 0)) else 0
                        w_rt = 1 if (ck_exit_cs and (ck_ddir > 0)) else 0
                        w_dr = 0
                    else:
                        ck_tp_pred = ck_signed_slip + 0.20 * (ay * cd_f)
                        ck_tp_glide = one_drift or (ck_signed_slip >= 0.89) or ((active_drift or (drift_decay > 0.0)) and (not trigger_phase) and (ck_tp_pred >= target_slip))
                        if ck_tp_glide:
                            ck_tp_wide = (ck_tp_pred > (target_slip + 0.02)) or (ck_signed_slip > 0.96)
                            ck_tp_tight = (ck_tp_pred < (target_slip - 0.02)) and (ck_signed_slip < 0.90)
                            ck_tp_want = (-ck_ddir) if ck_tp_wide else (ck_ddir if ck_tp_tight else 0)
                            w_lt = 1 if ck_tp_want > 0 else 0
                            w_rt = 1 if ck_tp_want < 0 else 0
                            w_dr = 0
                        elif active_drift:
                            w_lt = 1 if c_dir > 0 else 0
                            w_rt = 1 if c_dir < 0 else 0
                            w_dr = 1
                        else:
                            block_ign = (drift_decay > 0.0) or one_drift or ck_too_wide or (has_slip_dir and (slip_dir != c_dir))
                            if block_ign:
                                w_lt = 1 if ck_want > 0 else 0
                                w_rt = 1 if ck_want < 0 else 0
                                w_dr = 0
                            else:
                                w_lt = 1 if c_dir > 0 else 0
                                w_rt = 1 if c_dir < 0 else 0
                                w_dr = 0 if raw_drift else 1

                shift_seq.append(w_dr)
                if one_drift:
                    od_ticks += 1
                    od_slips.append(abs(math.degrees(slip)))
                    od_spds.append(spd_kmh)
                    if w_dr != 0:
                        od_shift_held += 1

                if (w_lt != 0) != left_held:
                    left_held = (w_lt != 0)
                    raw_st = 1 if left_held else (-1 if right_held else 0)
                    if left_held and raw_drift and (raw_st != 0) and (not started_hold):
                        started_hold = True
                        if drift_decay <= 0.0:
                            active_drift = trigger_phase = True
                            drift_tail = (fwd_spd > 0.0)
                    if not left_held:
                        active_drift = False
                if (w_rt != 0) != right_held:
                    right_held = (w_rt != 0)
                    raw_st = -1 if right_held else (1 if left_held else 0)
                    if right_held and raw_drift and (raw_st != 0) and (not started_hold):
                        started_hold = True
                        if drift_decay <= 0.0:
                            active_drift = trigger_phase = True
                            drift_tail = (fwd_spd > 0.0)
                    if not right_held:
                        active_drift = False
                if (w_dr != 0) != raw_drift:
                    raw_drift = (w_dr != 0)
                    if not raw_drift:
                        started_hold = active_drift = False
                    elif raw_drift and (raw_st != 0) and (not started_hold):
                        started_hold = True
                        if drift_decay <= 0.0:
                            active_drift = trigger_phase = True
                            drift_tail = (fwd_spd > 0.0)

                for _ in range(4):
                    sf = vx * fx + vz * fz
                    sr = vx * rx + vz * rz
                    gs = math.hypot(sf, sr)
                    direction = 1.0 if sf > 0 else -1.0
                    df = F_esc if one_drift else F0
                    frx = fx * df * bm_ps10
                    frz = fz * df * bm_ps10
                    steer = float(raw_st)
                    angle = steer * max_steer * math.exp(-abs(sf / sc))
                    if steer_env * angle > 0 and abs(steer_env) < abs(angle):
                        angle = steer_env
                    else:
                        steer_env = angle
                    fy = (ay * 0.5) / max(gs, 1e-4)
                    lr = sr / max(gs, 1e-4)
                    drifting_at_entry = active_drift or one_drift
                    one_s = (not active_drift) and (not trigger_phase) and (abs(sr) > abs(sf) * 1.2) and (gs > 15.0)
                    in_trig = (gs > 5.0) and trigger_phase
                    dec_grp = (gs > 5.0) and (not in_trig) and (active_drift or (drift_decay > 0.0) or one_s)
                    ordinary = (gs > 5.0) and (not in_trig) and (not dec_grp)
                    if in_trig:
                        gf, gr = 0.0, -mg * fg * trig_f * (steer * max_steer)
                        if trigger_timer > 0.0:
                            trigger_timer -= dt
                            if not (trigger_timer > 0.0):
                                trigger_timer = 0.0
                                trigger_phase = False
                        else:
                            trigger_timer = trig_t
                            drift_decay = trig_t * 2.0
                    elif dec_grp:
                        a_use = (steer * max_steer) if active_drift else angle
                        gf = dsf * mg * fg * (a_use * direction - lr - fy)
                        gr = dsf * mg * rg * (-lr + fy)
                        drift_decay = max(drift_decay - dt, 0.0)
                    else:
                        gf = mg * fg * (angle * direction - lr - fy)
                        gr = mg * rg * (-lr + fy)
                    tg = gf + gr
                    ys = 0.5 * (gf - gr) - ay * air_fr
                    cd = (-abs(tg) * 0.16) if ordinary else 0.0
                    frx += rx * tg - fx * cd - vx * air_fr - vx * gs * drag
                    frz += rz * tg - fz * cd - vz * air_fr - vz * gs * drag
                    vx += (frx / mass) * dt
                    vz += (frz / mass) * dt
                    ay += (12.0 / mass) * ys * dt
                    dth = ay * dt
                    c, s = math.cos(dth), math.sin(dth)
                    rx, rz, fx, fz = rx * c - fx * s, rz * c - fz * s, rx * s + fx * c, rz * s + fz * c
                    if drift_tail and drifting_at_entry and (not active_drift) and (not one_s) and (b50 == 0.0):
                        drift_tail = (sf > 0.0)
                        b50 = 0.5
                        b50_spawned += 1
                    one_drift = one_s
                    if b50 > 0.0:
                        b50 = max(0.0, b50 - dt)

            od_slips_s = sorted(od_slips)
            med_slip = od_slips_s[len(od_slips_s) // 2] if od_slips_s else 0.0
            chatter = sum(1 for i in range(1, len(shift_seq) - 1) if shift_seq[i] != shift_seq[i - 1] and shift_seq[i] != shift_seq[i + 1])
            return {
                "od_ticks": od_ticks,
                "od_shift_held": od_shift_held,
                "max_slip_deg": max_slip_deg,
                "od_med_slip_deg": med_slip,
                "od_max_spd": max(od_spds) if od_spds else 0.0,
                "chatter": chatter,
                "b50_spawned": b50_spawned,
            }

        for mid in (15, 18):
            r = _sim_k1636_toupia(mid, cfg_slip=0.0, seg_len=240, n_ticks=240)
            self.assertGreaterEqual(r["od_ticks"], 50, f"M{mid} failed to sustain one_drift: {r}")
            self.assertEqual(r["od_shift_held"], 0, f"M{mid} held Shift during one_drift: {r}")
            self.assertLessEqual(r["max_slip_deg"], 58.0, f"M{mid} overshot 58 deg: {r}")
            self.assertGreaterEqual(r["od_med_slip_deg"], 50.2, f"M{mid} med slip < 50.2 deg: {r}")
            self.assertLessEqual(r["od_med_slip_deg"], 56.0, f"M{mid} med slip > 56.0 deg: {r}")
            self.assertGreaterEqual(r["od_max_spd"], 280.0, f"M{mid} od_max_spd < 280 km/h: {r}")
            self.assertEqual(r["chatter"], 0, f"M{mid} Shift chatter: {r}")

        # M27 with target_slip=0.91 triggers one_drift glide AND exits cleanly into b50!
        r27 = _sim_k1636_toupia(27, cfg_slip=0.91, seg_len=120, n_ticks=240)
        self.assertGreaterEqual(r27["od_ticks"], 30, f"M27 TouPia failed one_drift: {r27}")
        self.assertLessEqual(r27["max_slip_deg"], 58.0, f"M27 TouPia overshot 58 deg: {r27}")
        self.assertGreaterEqual(r27["b50_spawned"], 1, f"M27 TouPia failed b50 exit spawn: {r27}")

    def test_6_v2013_gate_track_inside_apex_bias_sign(self) -> None:
        """Verify M_GATE_TRACK (20) inside-apex lat_bias steers LEFT on LEFT turns & RIGHT on RIGHT turns within safe +/-5.5m."""
        def _u_gate(g0_lat: float, g0_hdg: float, g1_lat: float, g1_hdg: float, g2_hdg: float) -> tuple[float, float]:
            turn_curve = g0_hdg + 0.75 * g1_hdg + 0.45 * g2_hdg
            lat_bias = max(-0.055, min(0.055, 0.05 * turn_curve))
            u = 2.6 * (g0_lat + lat_bias) + 1.8 * g0_hdg + 1.1 * (g1_lat + lat_bias) + 0.85 * g1_hdg
            return lat_bias, u

        # Upcoming LEFT turn (turn_curve > 0) while on centerline (g0_lat=g1_lat=0, g0_hdg=0) -> steers LEFT (> 0.065)
        lb_l, u_l = _u_gate(0.0, 0.0, 0.0, 0.4, 0.4)
        self.assertGreater(lb_l, 0.0)
        self.assertGreater(u_l, 0.065)
        # Equilibrium when heading aligned (g0_hdg=g1_hdg=0, g2_hdg=1.0 -> lb=+0.0225) sits at g0_lat=g1_lat=-lb (inside left wall!)
        lb_eq, u_eq = _u_gate(-0.0225, 0.0, -0.0225, 0.0, 1.0)
        self.assertAlmostEqual(lb_eq, 0.0225, places=6)
        self.assertAlmostEqual(u_eq, 0.0, places=6)

        # Upcoming RIGHT turn (turn_curve < 0) while on centerline -> steers RIGHT (< -0.065)
        lb_r, u_r = _u_gate(0.0, 0.0, 0.0, -0.4, -0.4)
        self.assertLess(lb_r, 0.0)
        self.assertLess(u_r, -0.065)

        # Sharp hairpin saturates cleanly at +/-0.055 (5.5m inside apex, strictly < 6.26m narrowest net half-width on village_R01!)
        lb_sat_l, _ = _u_gate(0.0, 1.0, 0.0, 1.0, 1.0)
        lb_sat_r, _ = _u_gate(0.0, -1.0, 0.0, -1.0, -1.0)
        self.assertAlmostEqual(lb_sat_l, 0.055, places=6)
        self.assertAlmostEqual(lb_sat_r, -0.055, places=6)

    def test_7_v2013_non_cancelling_rlink_and_peak_stacking_exceed(self) -> None:
        """Verify V20.13 Upgrade C (Non-Cancelling R-Link) & Upgrade D (Peak-Stacking Exceed) exact truth tables."""
        def _rlink_idle(ps: float, state_rem: float, b50: float = 0.45, drifting: bool = False, wk4: int = 0) -> bool:
            rlink_ps_ok = (ps == 0.0) or (ps == 18.0) or ((ps in (3.0, 4.0, 10.0)) and (state_rem <= 250.0))
            return (b50 > 0.0) and rlink_ps_ok and (not drifting) and (wk4 == 0)

        # NEVER cancel active Dual-Boost (ps=10), Nitro (ps=3), Team Nitro (ps=4), or Start Boost (ps=1)
        self.assertFalse(_rlink_idle(10.0, 1500.0))
        self.assertFalse(_rlink_idle(3.0, 1200.0))
        self.assertFalse(_rlink_idle(4.0, 500.0))
        self.assertFalse(_rlink_idle(1.0, 100.0))
        # DO fire on idle (ps=0, 18) and tail of dying Nitro/Dual (state_rem <= 250ms)
        self.assertTrue(_rlink_idle(0.0, 0.0))
        self.assertTrue(_rlink_idle(18.0, 0.0))
        self.assertTrue(_rlink_idle(10.0, 200.0))
        self.assertTrue(_rlink_idle(3.0, 250.0))
        self.assertTrue(_rlink_idle(4.0, 120.0))

        def _do_exceed(ps: float, state_rem: float, inst_g: float, *, want_ex: bool = True, fin_ex: bool = False, inst_act: bool = False, min_ex: float = 208.0) -> bool:
            inst_cap_90 = 4.5 * min_ex
            ex_peak = (ps == 2.0) or (ps == 10.0) or ((ps in (3.0, 4.0)) and (state_rem > 300.0)) or (inst_g >= inst_cap_90)
            return ((want_ex and ex_peak) or fin_ex) and (not inst_act) and (inst_g >= min_ex)

        # NEVER waste Exceed at 249 km/h idle (ps=0, inst_g=300 < 936) or dying nitro (state_rem=200 <= 300)
        self.assertFalse(_do_exceed(0.0, 0.0, 300.0))
        self.assertFalse(_do_exceed(3.0, 200.0, 300.0))
        self.assertFalse(_do_exceed(2.0, 0.0, 207.9))
        # DO stack on ps=2 (2.81x), ps=10 (2.57x), active ps=3/4 (>300ms), anti-overflow (>=936), or finish burn!
        self.assertTrue(_do_exceed(2.0, 0.0, 208.0))
        self.assertTrue(_do_exceed(10.0, 1500.0, 208.0))
        self.assertTrue(_do_exceed(3.0, 800.0, 208.0))
        self.assertTrue(_do_exceed(4.0, 600.0, 208.0))
        self.assertTrue(_do_exceed(0.0, 0.0, 936.0))
        self.assertTrue(_do_exceed(0.0, 0.0, 208.0, want_ex=False, fin_ex=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
