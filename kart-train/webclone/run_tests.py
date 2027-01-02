"""Run the share project's complete local test suite.

  python webclone/run_tests.py
  python webclone/run_tests.py --only rl,farm
  python webclone/run_tests.py --list
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "webclone"

# Add a new test command only in this list. Each group is run independently so
# one broken area does not hide failures in the groups after it.
TEST_GROUPS = [
    {"name": "webclone", "cwd": HERE, "commands": [
        ["-m", "unittest", "test_diagnostics", "test_appearance", "test_serve_offline", "test_mirror", "test_upstream_src", "test_run_tests", "test_launchers"],
    ]},
    {"name": "rl", "cwd": HERE / "rl", "commands": [
        ["-m", "unittest", "test_race_options", "test_kart_build", "test_virtual_walls", "test_virtual_maps", "test_model_import", "test_train_farthest", "test_train_device", "test_ksv_reference", "test_process_lifetime", "test_panel_custom", "test_panel_kart", "test_panel_model_export", "test_panel_keys_export", "test_fingering", "test_panel_ksv", "test_panel_spectate", "test_ksv_library", "test_environment_check", "test_panel_updates", "test_panel_overview", "test_panel_replays", "test_panel_sections", "test_panel_partial_replay", "test_autopilot", "test_coach", "test_chain", "test_native_engine", "test_cross_track", "test_demos", "test_imitate", "test_no_link"],
        ["node", "test-panel-refresh.mjs"],
    ]},
    {"name": "live", "cwd": HERE / "live", "commands": [
        ["-m", "unittest", "test_live", "test_live_build"],
        ["node", "test-live-hook.cjs"],
        ["node", "test-live-hook.cjs", "default-repeat"],
        ["node", "test-live-hook.cjs", "watch-pin-repeat"],
        ["node", "test-live-hook.cjs", "countdown"],
        ["node", "test-live-hook.cjs", "build"],
        ["node", "test-live-hook.cjs", "nolink"],
        ["node", "test-live-hook.cjs", "plain"],
        ["node", "test-live-hook.cjs", "record"],
        ["node", "test-live-hook.cjs", "replay-early-boost"],
        ["node", "test-live-clock.cjs"],
        ["node", "test-live-driver.cjs"],
        ["node", "test-live-appearance.cjs"],
        ["node", "test-live-trajectory.cjs"],
    ]},
    {"name": "farm", "cwd": HERE / "farm", "commands": [
        ["-m", "unittest", "test_farm", "test_load_balance", "test_worker_python"],
        ["node", "test_worker_dashboard.cjs"],
    ]},
    {"name": "bench", "cwd": HERE / "bench", "commands": [
        ["node", "test-rho-extract.cjs"],
        ["node", "test-shortcut-route.cjs"],
        ["node", "test-reverse-guard.cjs"],
        ["node", "test-ksv-reference.cjs"],
        ["node", "test-ksv-start.cjs"],
        ["node", "test-weak-start.cjs"],
        ["node", "test-no-link.cjs"],
        ["node", "test-ksv-merge.cjs"],
        ["node", "test-speed-tier.cjs"],
        ["node", "test-kart-build.cjs"],
        ["node", "test-start-phase.cjs"],
        ["node", "test-map-admission.cjs"],
        ["node", "test-trajectory-to-ksv.cjs"],
        ["node", "test-dual-boost.cjs"],
        ["node", "test-race-probe.cjs"],
        ["node", "test-obstacle-scene.cjs"],
        ["node", "test-track-sections.cjs"],
        ["node", "test-surface-parity.cjs"],
        ["node", "virtual-walls.test.mjs"],
    ]},
    {"name": "race-viewer", "cwd": HERE / "race-viewer", "commands": [
        ["-m", "unittest", "test_race_server"],
        ["node", "test-race-audio.mjs"],
        ["node", "test-mechanic-track.mjs"],
        ["node", "test-key-track.mjs"],
        ["node", "test-broadcast-hud.mjs"],
        ["node", "test-native-presentation.mjs"],
        ["node", "test-detail-policy.mjs"],
        ["node", "test-extras-state.mjs"],
        ["node", "test-viewer-build.mjs"],
        ["node", "test-play-camera.mjs"],
        ["node", "test-track-asset.mjs"],
    ]},
    {"name": "race", "cwd": HERE / "race", "commands": [["node", "test-race-format.mjs"]]},
    {"name": "map-viewer", "cwd": HERE / "map-viewer", "commands": [
        ["-m", "unittest", "test_viewer"],
        ["node", "section-alternates.test.mjs"],
        ["node", "section-catalog.test.mjs"],
        ["node", "section-contact.test.mjs"],
        ["node", "section-coverage-audit.test.mjs"],
        ["node", "section-data.test.mjs"],
        ["node", "section-diagnostics.test.mjs"],
        ["node", "section-jumps.test.mjs"],
        ["node", "section-picker.test.mjs"],
        ["node", "section-route.test.mjs"],
        ["node", "section-runtime.test.mjs"],
        ["node", "section-service.test.mjs"],
        ["node", "section-surface.test.mjs"],
        ["node", "section-topology.test.mjs"],
        ["node", "section-walls.test.mjs"],
        ["node", "section-work.test.mjs"],
    ]},
    {"name": "gpu-engine", "cwd": HERE / "gpu_engine" / "tests", "commands": [
        ["-m", "unittest",
         "test_frontier_explorer",
         "test_mab_greedy",
         "test_search",
         "test_search_and_bridge",
         "test_track_kart_and_engine",
         "test_unified_search_and_cli"],
    ]},
    {"name": "gpu-cuda-native", "cwd": HERE / "bench" / "gpu" / "cuda_native", "commands": [
        ["-m", "unittest",
         "test_cpp_orchestrator_contract",
         "test_cuda_native_parity_and_guards",
         "test_cuda_static",
         "test_megakernel_split",
         "test_obstacles_port"],
    ]},
    {"name": "gpu-m4", "cwd": HERE / "bench" / "gpu" / "m4", "commands": [
        ["-m", "unittest",
         "test_cuda_native_rl_parity",
         "test_gpu_engine",
         "test_krollout_autoreset_accum",
         "test_kuaila_kernel_parity",
         "test_macro_obs_contract",
         "test_multi_kart_map_parity",
         "test_obs_projection_and_fp32"],
    ]},
    {"name": "setup-check", "cwd": ROOT, "commands": [
        ["setup_env.py", "--check"],
    ]},
]


def node_path():
    """Prefer the bundled Node used by the Windows launcher, then PATH."""
    bundled = ROOT / ".tools" / "node" / ("node.exe" if os.name == "nt" else Path("bin") / "node")
    if bundled.is_file():
        return str(bundled)
    found = shutil.which("node")
    return found


def command_line(command, node):
    if command[0] == "node":
        if not node:
            return None
        return [node, *command[1:]]
    if command[0] == "setup_env.py":
        return [sys.executable, str(HERE / "setup_env.py"), *command[1:]]
    return [sys.executable, *command]


def format_command(command):
    return " ".join(str(part) for part in command)


def run_group(group, node):
    started = time.perf_counter()
    passed = True
    print(f"\n[{group['name']}]", flush=True)
    for command in group["commands"]:
        resolved = command_line(command, node)
        if resolved is None:
            print("  缺少 Node.js：找不到 .tools/node，也不在 PATH 中", flush=True)
            passed = False
            continue
        print(f"  $ {format_command(resolved)}", flush=True)
        try:
            result = subprocess.run(
                resolved,
                cwd=group["cwd"],
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                stdin=subprocess.DEVNULL,
            )
            if result.returncode != 0:
                passed = False
                print(f"  命令失败，退出码 {result.returncode}", flush=True)
        except OSError as error:
            passed = False
            print(f"  命令无法启动：{error}", flush=True)
    elapsed = time.perf_counter() - started
    mark = "通过" if passed else "失败"
    print(f"  {mark}（{elapsed:.1f} 秒）", flush=True)
    return passed, elapsed


def main(argv=None):
    parser = argparse.ArgumentParser(description="运行项目的全部测试")
    parser.add_argument("--only", help="只运行指定组，逗号分隔，例如 rl,farm")
    parser.add_argument("--list", action="store_true", help="列出测试组")
    parser.add_argument("--skip-check", action="store_true", help="跳过 setup_env.py --check")
    args = parser.parse_args(argv)

    names = [group["name"] for group in TEST_GROUPS]
    if args.list:
        print("\n".join(names))
        return 0
    selected = set(names)
    if args.only:
        selected = {name.strip() for name in args.only.split(",") if name.strip()}
        unknown = sorted(selected - set(names))
        if unknown:
            parser.error(f"未知测试组：{', '.join(unknown)}；可选：{', '.join(names)}")
    if args.skip_check:
        selected.discard("setup-check")

    node = node_path()
    print(f"Python: {sys.executable}", flush=True)
    print(f"Node: {node or '未找到'}", flush=True)
    results = []
    for group in TEST_GROUPS:
        if group["name"] in selected:
            results.append((group["name"], *run_group(group, node)))

    failed = [name for name, passed, _ in results if not passed]
    total = sum(elapsed for _, _, elapsed in results)
    print("\n汇总", flush=True)
    for name, passed, elapsed in results:
        print(f"  {'通过' if passed else '失败'}  {name}: {elapsed:.1f} 秒", flush=True)
    print(f"共 {len(results)} 组，失败 {len(failed)} 组，总耗时 {total:.1f} 秒", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
