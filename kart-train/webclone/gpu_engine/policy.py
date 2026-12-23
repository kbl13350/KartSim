"""Model-neutral policy boundary for same-device GPU simulation and search.

The simulation engine consumes physical actions; it does not own checkpoints,
model construction, or PPO code. Model integrations implement ``PolicyRuntime``
and are registered by checkpoint adapter name. The built-in macro PPO runtime
preserves the current V22 model family while allowing other model families to
plug into ``FrontierExplorer`` without changing CUDA or search code.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

import numpy as np
import torch

from .track_kart import assert_scheme_a_clean, ensure_webclone_sys_path
from .policy_actions import compute_v22_action_valid_mask


KART_MACRO_ACTION_SCHEMA = "kart_macro_v1"


@dataclass(frozen=True)
class PolicyDescription:
    """Checkpoint-declared model contract; model version belongs here, not in the engine."""

    adapter: str
    model_version: str
    architecture: str
    observation_dim: int
    action_dim: int
    action_schema: str
    action_repeat: int
    key_mode: str
    head_mode: str
    metadata: Mapping[str, Any]


class PolicyRuntime(Protocol):
    """Inference and observation adapter for a checkpoint running beside the GPU engine."""

    description: PolicyDescription
    metadata: Mapping[str, Any]
    model: Any
    def prepare_observations(
        self,
        engine_observer: Any,
        parent_indices: np.ndarray,
        states: Sequence[Any],
    ) -> None: ...

    def sample_actions_into(
        self,
        observations: torch.Tensor,
        temperatures: torch.Tensor,
        actions: torch.Tensor,
        *,
        mask_invalid_actions: bool | None = None,
    ) -> None: ...

    def constrain_actions(self, observations: torch.Tensor, actions: torch.Tensor) -> None: ...


PolicyRuntimeLoader = Callable[[Path, torch.device, Path, Mapping[str, Any]], PolicyRuntime]
_POLICY_LOADERS: dict[str, PolicyRuntimeLoader] = {}


def register_policy_adapter(name: str, loader: PolicyRuntimeLoader, *, replace: bool = False) -> None:
    """Register a checkpoint adapter without editing the simulator or search algorithm."""
    key = str(name).strip().lower()
    if not key:
        raise ValueError("Policy adapter name must not be empty")
    if key in _POLICY_LOADERS and not replace:
        raise ValueError(f"Policy adapter {key!r} is already registered")
    _POLICY_LOADERS[key] = loader


def _checkpoint_adapter(checkpoint: Mapping[str, Any]) -> str:
    model_config = checkpoint.get("model_config")
    model_config = model_config if isinstance(model_config, Mapping) else {}
    args = checkpoint.get("args")
    args = args if isinstance(args, Mapping) else {}
    explicit = checkpoint.get("policy_adapter") or model_config.get("policy_adapter")
    if explicit:
        return str(explicit).strip().lower()

    if str(checkpoint.get("schema", "")).startswith("v23_rejoin_policy_"):
        return "rejoin_ppo"

    # Backward compatibility for the existing macro PPO checkpoints. New model
    # families should write policy_adapter in their checkpoint metadata.
    arch = str(model_config.get("arch") or args.get("arch") or "").strip().lower()
    if arch in {"macro_transformer", "simba"} and isinstance(checkpoint.get("model_state_dict"), Mapping):
        return "macro_ppo"
    raise ValueError(
        "Checkpoint does not declare a registered policy_adapter; add its adapter name to checkpoint metadata "
        "and register a PolicyRuntime loader"
    )


def load_policy_runtime(
    checkpoint_path: str | Path,
    *,
    device: torch.device | str,
    webclone: str | Path,
) -> PolicyRuntime:
    """Load a model runtime onto a chosen device without passing or retaining the simulator."""
    path = Path(checkpoint_path)
    assert_scheme_a_clean(path)
    if not path.is_file():
        raise FileNotFoundError(f"Policy checkpoint not found: {path}")
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    if not isinstance(checkpoint, Mapping):
        raise ValueError("Policy checkpoint must be a mapping")
    adapter_name = _checkpoint_adapter(checkpoint)
    loader = _POLICY_LOADERS.get(adapter_name)
    if loader is None:
        raise ValueError(f"No PolicyRuntime loader is registered for checkpoint adapter {adapter_name!r}")
    return loader(path, torch.device(device), Path(webclone), checkpoint)


class _MacroPpoRuntime:
    """Adapter for the existing macro PPO action contract; new models use separate registered loaders."""

    def __init__(
        self,
        checkpoint_path: Path,
        device: torch.device,
        webclone: Path,
        checkpoint: Mapping[str, Any],
    ) -> None:
        from .search import load_v22_rl_policy, sample_v22_policy_actions_into

        ensure_webclone_sys_path(webclone)
        model, loaded = load_v22_rl_policy(
            checkpoint_path,
            device=device,
            webclone=webclone,
            checkpoint_data=checkpoint,
        )
        args = checkpoint.get("args")
        args = args if isinstance(args, Mapping) else {}
        action_repeat = int(loaded.get("action_repeat", 2))
        if action_repeat not in {1, 2}:
            raise ValueError("Macro PPO action_repeat must be 1 or 2")
        num_heads = int(loaded["num_heads"])
        obs_dim = int(loaded["obs_dim"])
        if num_heads < 6 or obs_dim < 122:
            raise ValueError(f"Unsupported macro policy shape: heads={num_heads}, obs_dim={obs_dim}")

        self.model = model
        self.args = dict(args)
        self.metadata = {
            **loaded,
            "mask_invalid_actions": bool(args.get("mask_invalid_entropy", args.get("mask_invalid_actions", True))),
        }
        self._sample = sample_v22_policy_actions_into
        self._action_mask = compute_v22_action_valid_mask
        model_config = checkpoint.get("model_config")
        model_config = model_config if isinstance(model_config, Mapping) else {}
        self.description = PolicyDescription(
            adapter="macro_ppo",
            model_version=str(checkpoint.get("model_version") or model_config.get("model_version") or "v22"),
            architecture=str(loaded["arch"]),
            observation_dim=obs_dim,
            action_dim=num_heads,
            action_schema=KART_MACRO_ACTION_SCHEMA,
            action_repeat=action_repeat,
            key_mode=str(loaded["key_mode"]),
            head_mode=str(loaded["head_mode"]),
            metadata=self.metadata,
        )

    def prepare_observations(
        self,
        engine_observer: Any,
        parent_indices: np.ndarray,
        states: Sequence[Any],
    ) -> None:
        bridge = engine_observer
        batch = int(bridge.envs)
        device = bridge.device
        parent_ids = np.asarray(parent_indices, dtype=np.int64)
        if parent_ids.shape != (batch,) or np.any(parent_ids < 0) or np.any(parent_ids >= len(states)):
            raise ValueError("Frontier parent indices must identify one state per simulator slot")
        selected_states = [states[int(index)] for index in parent_ids]
        prev_rows: list[list[float]] = []
        for state in selected_states:
            prefix = state.actions
            held = state.held_keys
            last = prefix[-1] if len(prefix) else (1, 0, 0, 0, 0, 0, 0)
            prev = prefix[-2] if len(prefix) > 1 else last
            prev_rows.append([
                float(held[2]), float(held[3]), float(held[4]),
                float(bool(last[5]) or bool(prev[5])), float(bool(last[6]) or bool(prev[6])),
                float(int(last[0]) == 2 or int(prev[0]) == 2),
            ])

        held_rows = torch.as_tensor([state.held_keys for state in selected_states], device=device, dtype=torch.int32)
        prev_rows_t = torch.as_tensor(prev_rows, device=device, dtype=torch.float32)
        raw_rows = torch.as_tensor([state.raw_steer_sign for state in selected_states], device=device, dtype=torch.float32)
        bridge.held_3.copy_(held_rows[:, 2:5])
        bridge.held_up.copy_(held_rows[:, 0])
        bridge.prev_act_6.copy_(prev_rows_t)
        bridge.raw_steer_sign.copy_(raw_rows)
        bridge.episode_wall_hits.copy_(torch.as_tensor([state.wall_ticks for state in selected_states], device=device, dtype=torch.int32))
        bridge.episode_rescues.copy_(torch.as_tensor([state.rescues for state in selected_states], device=device, dtype=torch.int32))
        bridge.episode_heavy_wall_slams.zero_()
        grounded = bridge.engine.read_grounded_4w()
        bridge.airborne_ticks.copy_((~grounded).to(dtype=torch.int32))
        bridge.prev_route_dist.copy_(bridge.vec_env.route_dist[:batch])
        telemetry = bridge.engine.read_live_telemetry()
        bridge.prev_slip.copy_(telemetry.slip_rad)
        bridge.assembler.compute(
            held_3=bridge.held_3,
            prev_act_6=bridge.prev_act_6,
            airborne_ticks=bridge.airborne_ticks,
            prev_slip=bridge.prev_slip,
            out=bridge._asm_obs_buf,
        )
        bridge._fill_extra_obs_dims_into(bridge._asm_obs_buf, bridge.obs_buf)

    def sample_actions_into(
        self,
        observations: torch.Tensor,
        temperatures: torch.Tensor,
        actions: torch.Tensor,
        *,
        mask_invalid_actions: bool | None = None,
    ) -> None:
        self._sample(
            self.model,
            observations,
            temperatures,
            actions,
            autocast_type=observations.device.type,
            per_slot_det=True,
            mask_invalid_actions=(
                bool(self.metadata["mask_invalid_actions"])
                if mask_invalid_actions is None else bool(mask_invalid_actions)
            ),
            key_mode=self.description.key_mode,
            sboost_protect_nitro_ms=float(self.metadata["sboost_protect_nitro_ms"]),
            sboost_dual_rlink_ms=float(self.metadata["sboost_dual_rlink_ms"]),
        )

    def constrain_actions(self, observations: torch.Tensor, actions: torch.Tensor) -> None:
        valid = self._action_mask(
            observations,
            key_mode=self.description.key_mode,
            num_heads=self.description.action_dim,
            sboost_protect_nitro_ms=float(self.metadata["sboost_protect_nitro_ms"]),
            sboost_dual_rlink_ms=float(self.metadata["sboost_dual_rlink_ms"]),
            actions=actions.float(),
        )
        actions.mul_(valid[:, : actions.shape[1]].to(dtype=actions.dtype))
        if actions.shape[1] > 6:
            one_drift = (observations[:, 123] > 0.5) if observations.shape[1] > 123 else torch.zeros(
                (observations.shape[0],), device=observations.device, dtype=torch.bool
            )
            drift_ok = (actions[:, 2] > 0) | one_drift
            actions[:, 6] *= drift_ok.to(actions.dtype)
            if actions.shape[1] > 7:
                actions[:, 7] *= (drift_ok & (actions[:, 6] == 0)).to(actions.dtype)


def _load_macro_ppo(
    checkpoint_path: Path,
    device: torch.device,
    webclone: Path,
    checkpoint: Mapping[str, Any],
) -> PolicyRuntime:
    return _MacroPpoRuntime(checkpoint_path, device, webclone, checkpoint)


class _RejoinPpoRuntime:
    """Model adapter for goal-conditioned rejoin policies used by handoff search."""

    def __init__(
        self,
        checkpoint_path: Path,
        device: torch.device,
        webclone: Path,
        checkpoint: Mapping[str, Any],
    ) -> None:
        from .search import sample_v22_policy_actions_into

        ensure_webclone_sys_path(webclone)
        try:
            from train_rejoin_policy import (  # noqa: PLC0415
                compute_rejoin_goal_token_12d,
                load_v23_rejoin_policy,
            )
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Optional RL policy adapter 'rejoin_ppo' requires train_rejoin_policy.py; "
                "core GPU simulation and search do not depend on RL trainer modules."
            ) from exc

        model, loaded = load_v23_rejoin_policy(
            checkpoint_path,
            device=device,
            checkpoint_data=checkpoint,
        )
        model_config = loaded.get("model_config") if isinstance(loaded.get("model_config"), Mapping) else {}
        args = loaded.get("args") if isinstance(loaded.get("args"), Mapping) else {}
        self.model = model
        self.metadata = dict(loaded)
        self.compute_goal_fn = compute_rejoin_goal_token_12d
        self._sample = sample_v22_policy_actions_into
        self._action_mask = compute_v22_action_valid_mask
        self.description = PolicyDescription(
            adapter="rejoin_ppo",
            model_version=str(checkpoint.get("model_version") or checkpoint.get("schema") or "v23_rejoin"),
            architecture=str(loaded.get("arch") or getattr(model, "arch_name", "rejoin")),
            observation_dim=int(model_config.get("obs_dim", getattr(model, "obs_dim", 135))),
            action_dim=int(model_config.get("num_heads", getattr(model, "num_heads", 8))),
            action_schema=KART_MACRO_ACTION_SCHEMA,
            action_repeat=int(args.get("action_repeat", 1) or 1),
            key_mode="direct",
            head_mode=str(getattr(model, "head_mode", "independent")),
            metadata=self.metadata,
        )

    def prepare_observations(
        self,
        _engine_observer: Any,
        _parent_indices: np.ndarray,
        _states: Sequence[Any],
    ) -> None:
        raise RuntimeError("Rejoin observations require a goal token from a handoff search context")

    def sample_actions_into(
        self,
        observations: torch.Tensor,
        temperatures: torch.Tensor,
        actions: torch.Tensor,
        *,
        mask_invalid_actions: bool | None = None,
    ) -> None:
        self._sample(
            self.model,
            observations,
            temperatures,
            actions,
            autocast_type=observations.device.type,
            per_slot_det=True,
            mask_invalid_actions=(
                bool(self.metadata.get("mask_invalid_actions", False))
                if mask_invalid_actions is None else bool(mask_invalid_actions)
            ),
            key_mode=self.description.key_mode,
            sboost_protect_nitro_ms=float(self.metadata.get("sboost_protect_nitro_ms", 250.0)),
            sboost_dual_rlink_ms=float(self.metadata.get("sboost_dual_rlink_ms", 0.0)),
        )

    def constrain_actions(self, observations: torch.Tensor, actions: torch.Tensor) -> None:
        valid = self._action_mask(
            observations,
            key_mode=self.description.key_mode,
            num_heads=self.description.action_dim,
            sboost_protect_nitro_ms=float(self.metadata.get("sboost_protect_nitro_ms", 250.0)),
            sboost_dual_rlink_ms=float(self.metadata.get("sboost_dual_rlink_ms", 0.0)),
            actions=actions.float(),
        )
        actions.mul_(valid[:, : actions.shape[1]].to(dtype=actions.dtype))


def _load_rejoin_ppo(
    checkpoint_path: Path,
    device: torch.device,
    webclone: Path,
    checkpoint: Mapping[str, Any],
) -> PolicyRuntime:
    return _RejoinPpoRuntime(checkpoint_path, device, webclone, checkpoint)


register_policy_adapter("macro_ppo", _load_macro_ppo)
register_policy_adapter("rejoin_ppo", _load_rejoin_ppo)
