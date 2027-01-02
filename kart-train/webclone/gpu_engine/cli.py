"""Unified CLI entrypoint for ``gpu_engine``.

    python -m gpu_engine <replay|verify|window|beam|frontier_explore|kuaila|rebuild|cash|dp|bench|mab_greedy>

All subcommands enforce STRICT Scheme-A purity, support ``--dry-run`` on pure CPU
(``CUDA_VISIBLE_DEVICES=""``), and resolve tracks & karts generically with zero hardcoded map/kart IDs.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .engine import (
    EngineConfig,
    KartCudaEngine,
    export_8ms_fingering_json,
    load_seed_want_keys,
    verify_triple_admission_gate,
)
from .search import (
    BellmanDPSweeper,
    CornerRebuilder,
    HandoffCasher,
    KuailaTransplanter,
    MacroBeamSearcher,
    WindowOptimizer,
    build_bellman_sectors,
)
from .frontier_explorer import FrontierExploreConfig, FrontierExplorer, frontier_exit_code
from .track_kart import (
    TrackKartCatalog,
    assert_scheme_a_clean,
)


def _add_common_engine_args(p: argparse.ArgumentParser, *, default_envs: int = 1024) -> None:
    p.add_argument("--track", default="", help="Track ID or .1s path (auto-inferred when --seed is given)")
    p.add_argument("--kart", default="", help="Kart itemId or systemKey (auto-inferred when --seed is given)")
    p.add_argument("--kart-build", default="", help="Optional garage build code")
    p.add_argument("--laps", type=int, default=0, help="Explicit lap count override (0 = track/seed default)")
    p.add_argument("--tick-ms", type=int, default=8, help="Simulation tick duration in ms")
    p.add_argument("--backend", choices=("cuda_native", "triton", "cpu"), default="cuda_native")
    p.add_argument("--envs", type=int, default=default_envs, help="Parallel GPU environment count")
    p.add_argument(
        "--verify-js", action="store_true", default=False,
        help="Run official Node.js 0-ULP verification before promoting a full route",
    )
    p.add_argument("--dry-run", action="store_true", default=False, help="Validate config & emit plan JSON on CPU without GPU")


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m gpu_engine",
        description="Unified Map-Agnostic & Kart-Agnostic GPU CUDA Simulation & Search Engine",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    # 1. replay
    p_rep = sub.add_parser("replay", help="Replay a STRICT Scheme-A trajectory and emit physics/airborne profile")
    _add_common_engine_args(p_rep, default_envs=1)
    p_rep.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms fingering JSON")
    p_rep.add_argument("--out", default="", help="Optional output re-exported 8ms fingering JSON")

    # 2. verify
    p_ver = sub.add_parser("verify", help="Run STRICT Scheme-A Triple Admission Gate (airborne==0, wall<=max, fingering, JS 0-ULP)")
    p_ver.add_argument("--seed", required=True, help="Candidate 8ms fingering JSON to verify")
    p_ver.add_argument("--track", default="", help="Optional explicit track override")
    p_ver.add_argument("--max-wall-ticks", type=int, default=0, help="Maximum permitted wall-contact ticks (default: 0)")
    p_ver.add_argument("--no-js", action="store_true", default=False, help="Skip Node.js subprocess (run Scheme-A + audit + fingering only)")
    p_ver.add_argument("--dry-run", action="store_true", default=False)

    # 3. window
    p_win = sub.add_parser("window", help="Sliding/sector-clamped window & sparse event-edge timing optimizer")
    _add_common_engine_args(p_win, default_envs=4096)
    p_win.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms seed JSON")
    p_win.add_argument("--out", required=True, help="Output refined 8ms fingering JSON")
    p_win.add_argument("--handoff-dir", default="", help="Optional directory to export .npz handoff prefixes")
    p_win.add_argument("--window-ticks", type=int, default=800)
    p_win.add_argument("--max-windows", type=int, default=0)
    p_win.add_argument("--start-tick-min", type=int, default=0)
    p_win.add_argument("--end-tick-max", type=int, default=0)
    p_win.add_argument("--max-wall-ticks", type=int, default=0)
    p_win.add_argument("--micro-polish", action=argparse.BooleanOptionalAction, default=True)

    # 4. beam
    p_bm = sub.add_parser("beam", help="29-primitive receding-horizon macro beam search")
    _add_common_engine_args(p_bm, default_envs=8192)
    p_bm.add_argument("--seed", default="", help="Optional STRICT Scheme-A seed JSON")
    p_bm.add_argument("--out-dir", required=True, help="Output directory for beam search artifacts")
    p_bm.add_argument("--segment-ticks", type=int, default=40)
    p_bm.add_argument("--beam-width", type=int, default=64)
    p_bm.add_argument("--max-steps", type=int, default=320)
    p_bm.add_argument("--max-wall-ticks", type=int, default=0)

    # Forward exploration needs no pre-existing trajectory or centerline.
    p_fx = sub.add_parser(
        "frontier_explore",
        help="Seed-free strict-clean forward frontier exploration",
        epilog=("Exit codes: 0=officially verified finish, 3=usable partial frontier or pending finish candidate, "
                "4=no reusable progress. Runtime errors use 1; argument errors use 2."),
    )
    _add_common_engine_args(p_fx, default_envs=2048)
    p_fx.add_argument("--seed", default="", help="Optional self-generated clean frontier JSON to resume from")
    p_fx.add_argument("--policy-ckpt", default="", help="Optional STRICT Scheme-A AR6/obs-normalized policy checkpoint sampled as a stratified macro-proposal prior")
    p_fx.add_argument("--out-dir", required=True, help="Output folder for frontier, finish, and gate artifacts")
    p_fx.add_argument("--beam-width", type=int, default=24)
    p_fx.add_argument("--segment-ticks", type=int, default=240, help="8ms simulator ticks per expansion segment (even pairs are 16ms decisions)")
    p_fx.add_argument("--filter-ticks", type=int, default=1, help="Ticks per admission-check chunk; 1 kills dirty branches after each 8ms tick")
    p_fx.add_argument("--max-segments", type=int, default=4096)
    p_fx.add_argument("--max-wall-drop-kmh", type=float, default=5.0, help="Allow gentle rubs through this speed drop; reject any larger drop")
    p_fx.add_argument("--max-backtracks", type=int, default=3)
    p_fx.add_argument("--retry-widening", type=int, default=3)
    p_fx.add_argument("--spatial-bin-m", type=float, default=24.0)
    p_fx.add_argument("--heading-bins", type=int, default=8)
    p_fx.add_argument("--suffix-segments", type=int, default=48)
    p_fx.add_argument("--rng-seed", type=int, default=0)

    # 5. kuaila
    p_kl = sub.add_parser("kuaila", help="Scrub-drift detector & symmetric #313 repeat_down low-slip transplanter")
    _add_common_engine_args(p_kl, default_envs=2048)
    p_kl.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms seed JSON")
    p_kl.add_argument("--out-dir", required=True, help="Output directory")
    p_kl.add_argument("--handoff-dir", default="", help="Optional .npz handoff export directory")
    p_kl.add_argument("--top-blocks", type=int, default=8)
    p_kl.add_argument("--start-tick-min", type=int, default=0)
    p_kl.add_argument("--end-tick-max", type=int, default=0)

    # 6. rebuild
    p_rb = sub.add_parser("rebuild", help="Pure-geometry raceline corner-bleeding diagnosis & composite corner rebuilder")
    _add_common_engine_args(p_rb, default_envs=2048)
    p_rb.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms seed JSON")
    p_rb.add_argument("--out-dir", required=True, help="Output directory")
    p_rb.add_argument("--raceline-json", default="", help="Optional pure-geometry minimum-curvature raceline JSON/NPZ")
    p_rb.add_argument("--handoff-dir", default="", help="Optional .npz handoff export directory")
    p_rb.add_argument("--top-corners", type=int, default=6)
    p_rb.add_argument("--start-tick-min", type=int, default=0)
    p_rb.add_argument("--end-tick-max", type=int, default=0)

    # 7. cash
    p_cs = sub.add_parser("cash", help="Closed-loop 3-way Active-Track / RL-Sprint + Phase-Shift handoff casher")
    _add_common_engine_args(p_cs, default_envs=512)
    p_cs.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms seed JSON")
    p_cs.add_argument("--handoff-dir", required=True, help="Directory of .npz handoff prefixes")
    p_cs.add_argument("--out", required=True, help="Output cashed 8ms fingering JSON")
    p_cs.add_argument("--rl-ckpt", default="", help="Optional STRICT Scheme-A V22/V23 RL checkpoint")
    p_cs.add_argument("--rejoin-ckpt", default="", help="Optional STRICT Scheme-A V23 Rejoin checkpoint")
    p_cs.add_argument("--max-handoffs", type=int, default=32)
    p_cs.add_argument("--max-wall-ticks", type=int, default=0)
    p_cs.add_argument("--max-wall-drop", dest="max_wall_drop_kmh", type=float, default=5.0)
    p_cs.add_argument("--mask-invalid-actions", action=argparse.BooleanOptionalAction, default=True)

    # 8. dp
    p_dp = sub.add_parser("dp", help="N-sector backward Bellman DP sweep with Conservative Value Triple-Gate")
    _add_common_engine_args(p_dp, default_envs=2048)
    p_dp.add_argument("--seed", required=True, help="Initial STRICT Scheme-A 8ms PB seed JSON")
    p_dp.add_argument("--work-dir", required=True, help="Working directory for sector sweeps & locked PBs")
    p_dp.add_argument("--num-sectors", type=int, default=16)
    p_dp.add_argument("--overlap-ticks", type=int, default=80)
    p_dp.add_argument("--start-sector", type=int, default=0, help="Starting sector (0 = num_sectors)")
    p_dp.add_argument("--end-sector", type=int, default=1)
    p_dp.add_argument("--parity", choices=("all", "even", "odd"), default="all")
    p_dp.add_argument("--rl-ckpt", default="", help="Optional STRICT Scheme-A V22/V23 RL checkpoint")
    p_dp.add_argument("--rejoin-ckpt", default="", help="Optional STRICT Scheme-A V23 Rejoin checkpoint")
    p_dp.add_argument("--raceline-json", default="", help="Optional pure-geometry raceline JSON/NPZ")
    p_dp.add_argument("--value-ckpt", default="", help="Optional V23 Conservative Value Ensemble checkpoint")

    # 9. bench
    p_bn = sub.add_parser("bench", help="Throughput benchmark (M env-ticks/s) for KartCudaEngine on any track & kart")
    _add_common_engine_args(p_bn, default_envs=8192)
    p_bn.add_argument("--seed", default="", help="Optional STRICT Scheme-A seed JSON to infer track/kart & actions")
    p_bn.add_argument("--k-ticks", type=int, default=40, help="Fused rollout chunk length K")
    p_bn.add_argument("--iters", type=int, default=25, help="Benchmark iterations")
    p_bn.add_argument("--warmup", type=int, default=5, help="Warmup iterations")

    # Segment-wise greedy search
    p_mab = sub.add_parser("mab_greedy", help="Map- and kart-agnostic clean-lap segment optimizer")
    _add_common_engine_args(p_mab, default_envs=2048)
    p_mab.add_argument("--seed", required=True, help="Input STRICT Scheme-A 8ms PB seed JSON")
    p_mab.add_argument("--work-dir", required=True, help="Working directory for accepted PB and telemetry")
    p_mab.add_argument("--iterations", type=int, default=100)
    p_mab.add_argument("--raceline-json", default="")
    p_mab.add_argument("--rejoin-ckpt", default="")
    p_mab.add_argument("--rl-ckpt", default="")
    p_mab.add_argument("--exit-feedback-dir", default="")
    p_mab.add_argument("--bridge-min-ticks", type=int, default=32)
    p_mab.add_argument("--bridge-max-ticks", type=int, default=160)
    p_mab.add_argument("--top-k-bridge", type=int, default=16)
    p_mab.add_argument("--resume-state", default="")
    p_mab.add_argument("--use-thompson", action="store_true")
    p_mab.add_argument("--rng-seed", type=int, default=0)
    p_mab.add_argument("--max-wall-ticks", type=int, default=24)
    p_mab.add_argument("--max-segment-wall-ticks", type=int, default=8)
    p_mab.add_argument("--max-wall-drop", dest="max_wall_drop_kmh", type=float, default=5.0)

    return ap


def _resolve_from_cli_args(args: argparse.Namespace, *, load_assets: bool) -> Any:
    catalog = TrackKartCatalog()
    seed_arg = getattr(args, "seed", "") or None
    track_arg = getattr(args, "track", "") or None
    kart_raw = getattr(args, "kart", "")
    kart_arg: int | str | None = None
    if str(kart_raw).strip() != "":
        s = str(kart_raw).strip()
        kart_arg = int(s) if s.isdigit() else s
    laps_arg = int(args.laps) if getattr(args, "laps", 0) and int(args.laps) > 0 else None

    return catalog.resolve(
        track=track_arg,
        kart=kart_arg,
        seed_json=seed_arg,
        laps=laps_arg,
        tick_ms=int(getattr(args, "tick_ms", 8)),
        kart_build=str(getattr(args, "kart_build", "")),
        strict_blocklist=True,
        load_assets=load_assets,
    )


def _validate_all_cli_paths(args: argparse.Namespace) -> None:
    for attr in ("seed", "out", "out_dir", "work_dir", "handoff_dir", "raceline_json", "rl_ckpt", "rejoin_ckpt", "value_ckpt", "exit_feedback_dir", "resume_state", "policy_ckpt"):
        val = getattr(args, attr, None)
        if val:
            assert_scheme_a_clean(val)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    _validate_all_cli_paths(args)
    cmd = str(args.command)
    if cmd == "frontier_explore":
        if int(args.tick_ms) != 8:
            parser.error("frontier_explore requires 8ms simulator ticks")
        if int(args.filter_ticks) != 1:
            parser.error("frontier_explore requires --filter-ticks 1 for immediate dirty-branch pruning")
        if not 0.0 <= float(args.max_wall_drop_kmh) <= 5.0:
            parser.error("frontier_explore max wall speed drop must be in [0, 5] km/h")


    if cmd == "verify":
        if args.dry_run:
            assert_scheme_a_clean(args.seed, args.track)
            print(
                json.dumps(
                    {
                        "command": "verify",
                        "dry_run": True,
                        "scheme_a_strict": True,
                        "seed": str(args.seed),
                        "max_wall_ticks": int(args.max_wall_ticks),
                        "run_js": not bool(args.no_js),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        res = verify_triple_admission_gate(
            args.seed,
            track=args.track or None,
            max_wall_ticks=int(args.max_wall_ticks),
            run_js=not bool(args.no_js),
        )
        print(
            json.dumps(
                {
                    "passed": res.passed,
                    "stage": res.stage,
                    "scheme_a_clean": res.scheme_a_clean,
                    "airborne_starts": res.airborne_starts,
                    "wall_ticks": res.wall_ticks,
                    "rescues": res.rescues,
                    "heavy_slams": res.heavy_slams,
                    "fingering_ok": res.fingering_ok,
                    "js_zero_ulp": res.js_zero_ulp,
                    "race_ms": res.race_ms,
                    "ticks": res.ticks,
                    "reason": res.reason,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0 if res.passed else 1

    if args.dry_run:
        resolved = _resolve_from_cli_args(args, load_assets=False)
        plan: dict[str, Any] = {
            "command": cmd,
            "dry_run": True,
            "scheme_a_strict": True,
            "track": resolved.track.track_id,
            "base_track": resolved.track.base_track_id,
            "laps": resolved.track.laps,
            "kart": resolved.kart.kart_id,
            "kart_build": resolved.kart.kart_build,
            "tick_ms": resolved.tick_ms,
            "physics_version": resolved.physics_version,
            "backend": args.backend,
            "envs": int(args.envs),
            "obstacles_available": bool(resolved.obstacles and resolved.obstacles.available),
            "obstacles_supported": bool(resolved.obstacles and resolved.obstacles.supported),
        }
        if cmd == "mab_greedy":
            plan.update({"work_dir": str(args.work_dir), "iterations": int(args.iterations),
                         "bridge_min_ticks": int(args.bridge_min_ticks), "bridge_max_ticks": int(args.bridge_max_ticks),
                         "top_k_bridge": int(args.top_k_bridge), "resume_state": str(args.resume_state),
                         "exit_feedback_dir": str(args.exit_feedback_dir), "verify_js": bool(args.verify_js),
                         "use_thompson": bool(args.use_thompson), "rng_seed": int(args.rng_seed),
                         "max_wall_ticks": int(args.max_wall_ticks),
                         "max_segment_wall_ticks": int(args.max_segment_wall_ticks),
                         "max_wall_drop_kmh": float(args.max_wall_drop_kmh)})
        if cmd == "frontier_explore":
            plan.update({
                "out_dir": str(args.out_dir),
                "seed_frontier": str(args.seed),
                "policy_ckpt": str(args.policy_ckpt),
                "beam_width": int(args.beam_width),
                "segment_ticks_8ms": int(args.segment_ticks),
                "filter_ticks": int(args.filter_ticks),
                "max_wall_drop_kmh": float(args.max_wall_drop_kmh),
                "max_backtracks": int(args.max_backtracks),
                "retry_widening": int(args.retry_widening),
                "suffix_segments": int(args.suffix_segments),
                "verify_js": bool(args.verify_js),
                "centerline_raceline": None,
                "requires_finished_seed": False,
            })
        if cmd == "dp" and Path(args.seed).is_file():
            wk, _ = load_seed_want_keys(args.seed, strict=True)
            s_hi = int(args.start_sector) if int(args.start_sector) > 0 else None
            secs = build_bellman_sectors(
                int(wk.shape[0]),
                num_sectors=int(args.num_sectors),
                overlap_ticks=int(args.overlap_ticks),
                start_sector=s_hi,
                end_sector=int(args.end_sector),
                parity=str(args.parity),
            )
            plan["sectors"] = [s.label for s in secs]
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0

    resolved = _resolve_from_cli_args(args, load_assets=(args.backend != "cpu"))
    is_frontier = str(args.command) == "frontier_explore"
    cfg = EngineConfig(
        envs=int(args.envs),
        backend=str(args.backend),
        snapshot_capacity=(int(args.beam_width) * (int(args.max_backtracks) + 2) if is_frontier else 0),
        heavy_wall_slam_kmh=(float(args.max_wall_drop_kmh) if is_frontier else 25.0),
    )

    with KartCudaEngine(resolved, cfg) as engine:
        if cmd == "frontier_explore":
            config = FrontierExploreConfig(
                out_dir=args.out_dir,
                beam_width=int(args.beam_width),
                segment_ticks=int(args.segment_ticks),
                filter_ticks=int(args.filter_ticks),
                max_segments=int(args.max_segments),
                max_wall_drop_kmh=float(args.max_wall_drop_kmh),
                max_backtracks=int(args.max_backtracks),
                retry_widening=int(args.retry_widening),
                spatial_bin_m=float(args.spatial_bin_m),
                heading_bins=int(args.heading_bins),
                verify_js=bool(args.verify_js),
                seed=int(args.rng_seed),
                seed_json=args.seed or None,
                suffix_segments=int(args.suffix_segments),
                policy_ckpt=args.policy_ckpt or None,
            )
            result = FrontierExplorer(engine, config).run()
            print(json.dumps(result, indent=2, ensure_ascii=False), flush=True)
            return frontier_exit_code(result)

        if cmd == "mab_greedy":
            from .mab_greedy import GreedySegmentOptimizer, MabGreedyConfig
            wk, _ = load_seed_want_keys(args.seed, strict=True)
            raceline = None
            if args.raceline_json:
                from .search import load_pure_geom_raceline
                raceline = load_pure_geom_raceline(args.raceline_json)
            config = MabGreedyConfig(work_dir=args.work_dir, resume_state=args.resume_state or None,
                                     exit_feedback_dir=args.exit_feedback_dir or None,
                                     rejoin_ckpt=args.rejoin_ckpt or None, rl_ckpt=args.rl_ckpt or None,
                                     verify_js=bool(args.verify_js), bridge_min_ticks=int(args.bridge_min_ticks),
                                     bridge_max_ticks=int(args.bridge_max_ticks), top_k=int(args.top_k_bridge),
                                     iterations=int(args.iterations), use_thompson=bool(args.use_thompson), seed=int(args.rng_seed),
                                     max_wall_ticks=int(args.max_wall_ticks),
                                     max_segment_wall_ticks=int(args.max_segment_wall_ticks),
                                     max_wall_drop_kmh=float(args.max_wall_drop_kmh))
            optimizer = GreedySegmentOptimizer(engine, wk, config, raceline=raceline)
            result = optimizer.run()
            print(json.dumps({"iterations_completed": len(result), "best_race_ms": optimizer.best_race_ms,
                              "segments": len(optimizer.segments), "telemetry": result}, indent=2, ensure_ascii=False), flush=True)
            return 0

        if cmd == "replay":
            wk, _ = load_seed_want_keys(args.seed, strict=True)
            prof = engine.profile_trajectory(wk, capture_snapshots=False)
            if args.out:
                export_8ms_fingering_json(
                    args.out,
                    prof.wk,
                    resolved=engine.resolved,
                    race_ms=prof.race_ms,
                    airborne_starts=prof.airborne_starts,
                    wall_ticks=prof.wall_ticks,
                    rescues=prof.rescues,
                    heavy_slams=prof.heavy_slams,
                )
            out_doc = {
                "done": prof.done,
                "physics_version": engine.resolved.physics_version,
                "race_ms": prof.race_ms,
                "ticks": prof.ticks,
                "airborne_starts": prof.airborne_starts,
                "wall_ticks": prof.wall_ticks,
                "heavy_slams": prof.heavy_slams,
                "rescues": prof.rescues,
                "ps2_ticks": prof.ps2_ticks,
                "dual_ticks": prof.dual_ticks,
                "rdown_ticks": prof.rdown_ticks,
            }
            if args.verify_js:
                target = Path(args.out) if args.out else Path(args.seed)
                gate = engine.verify_trajectory(target)
                out_doc["js_zero_ulp"] = gate.js_zero_ulp
                if not gate.passed:
                    print(json.dumps(out_doc, indent=2, ensure_ascii=False))
                    return 1
            print(json.dumps(out_doc, indent=2, ensure_ascii=False))
            return 0

        if cmd == "window":
            opt = WindowOptimizer(engine, max_wall_ticks=int(args.max_wall_ticks))
            res_d = opt.run(
                args.seed,
                out_json=args.out,
                handoff_dir=args.handoff_dir or None,
                window_ticks=int(args.window_ticks),
                max_windows=int(args.max_windows),
                micro_polish=bool(args.micro_polish),
                start_tick_min=int(args.start_tick_min),
                end_tick_max=int(args.end_tick_max),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "beam":
            beam = MacroBeamSearcher(
                engine,
                segment_ticks=int(args.segment_ticks),
                beam_width=int(args.beam_width),
                max_wall_ticks=int(args.max_wall_ticks),
                max_wall_drop_kmh=float(getattr(args, "max_wall_drop_kmh", 5.0)),
            )
            res_d = beam.run(
                out_dir=args.out_dir,
                seed_json=args.seed or None,
                max_steps=int(args.max_steps),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "kuaila":
            kl = KuailaTransplanter(engine)
            res_d = kl.run(
                args.seed,
                out_dir=args.out_dir,
                handoff_dir=args.handoff_dir or None,
                top_blocks=int(args.top_blocks),
                start_tick_min=int(args.start_tick_min),
                end_tick_max=int(args.end_tick_max),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "rebuild":
            rb = CornerRebuilder(engine)
            res_d = rb.run(
                args.seed,
                out_dir=args.out_dir,
                raceline_json=args.raceline_json or None,
                handoff_dir=args.handoff_dir or None,
                top_corners=int(args.top_corners),
                start_tick_min=int(args.start_tick_min),
                end_tick_max=int(args.end_tick_max),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "cash":
            casher = HandoffCasher(
                engine,
                rl_ckpt=args.rl_ckpt or None,
                rejoin_ckpt=args.rejoin_ckpt or None,
                mask_invalid_actions=bool(args.mask_invalid_actions),
                max_wall_ticks=int(args.max_wall_ticks),
            )
            res_d = casher.run(
                args.seed,
                args.handoff_dir,
                out_json=args.out,
                max_handoffs=int(args.max_handoffs),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "dp":
            dp = BellmanDPSweeper(
                engine,
                num_sectors=int(args.num_sectors),
                overlap_ticks=int(args.overlap_ticks),
                rl_ckpt=args.rl_ckpt or None,
                rejoin_ckpt=args.rejoin_ckpt or None,
                raceline_json=args.raceline_json or None,
                value_ckpt=args.value_ckpt or None,
            )
            s_hi = int(args.start_sector) if int(args.start_sector) > 0 else None
            res_d = dp.run(
                args.seed,
                work_dir=args.work_dir,
                start_sector=s_hi,
                end_sector=int(args.end_sector),
                parity=str(args.parity),
                verify_js=bool(args.verify_js),
            )
            print(json.dumps(res_d, indent=2, ensure_ascii=False))
            return 0

        if cmd == "bench":
            import torch  # noqa: PLC0415

            K = max(1, int(args.k_ticks))
            B = engine.envs
            wk_seq = np.zeros((K, B, 7), dtype=np.uint8)
            wk_seq[:, :, 0] = 1
            for _ in range(max(0, int(args.warmup))):
                engine.rollout_batch_8ms(wk_seq, solver_fast=True)
            if engine.device.type == "cuda":
                torch.cuda.synchronize(engine.device)
            t0 = time.perf_counter()
            iters = max(1, int(args.iters))
            for _ in range(iters):
                engine.rollout_batch_8ms(wk_seq, solver_fast=True)
            if engine.device.type == "cuda":
                torch.cuda.synchronize(engine.device)
            elapsed = max(1e-9, time.perf_counter() - t0)
            total_ticks = iters * K * B
            print(
                json.dumps(
                    {
                        "track": engine.resolved.track.track_id,
                        "kart": engine.resolved.kart.kart_id,
                        "backend": engine.backend,
                        "envs": B,
                        "k_ticks": K,
                        "iters": iters,
                        "elapsed_s": round(elapsed, 4),
                        "env_ticks_per_s": round(total_ticks / elapsed, 1),
                        "m_env_ticks_per_s": round((total_ticks / elapsed) / 1e6, 3),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
