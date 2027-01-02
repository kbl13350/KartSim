#include <torch/extension.h>
#include <c10/cuda/CUDAGuard.h>
#include <c10/cuda/CUDAStream.h>

#include "kart_megakernel.h"
#include "search_orchestrator.h"

#include <algorithm>
#include <cstdint>
#include <string>
#include <vector>

namespace py = pybind11;

namespace kart_cuda {

namespace {

at::Tensor get_tensor(const py::dict& d, const char* key) {
    TORCH_CHECK(d.contains(key), "KartCudaContext missing tensor key: ", key);
    return d[key].cast<at::Tensor>();
}

template <typename T>
T* req_mut_ptr(const py::dict& d, const char* key, c10::ScalarType dtype, int dev_idx) {
    at::Tensor t = get_tensor(d, key);
    TORCH_CHECK(t.is_cuda(), "Tensor '", key, "' must be on CUDA");
    TORCH_CHECK(t.get_device() == dev_idx, "Tensor '", key, "' device mismatch");
    TORCH_CHECK(t.scalar_type() == dtype, "Tensor '", key, "' dtype mismatch");
    TORCH_CHECK(t.is_contiguous(), "Tensor '", key, "' must be contiguous");
    return t.data_ptr<T>();
}

template <typename T>
const T* req_const_ptr(const py::dict& d, const char* key, c10::ScalarType dtype, int dev_idx) {
    at::Tensor t = get_tensor(d, key);
    TORCH_CHECK(t.is_cuda(), "Tensor '", key, "' must be on CUDA");
    TORCH_CHECK(t.get_device() == dev_idx, "Tensor '", key, "' device mismatch");
    TORCH_CHECK(t.scalar_type() == dtype, "Tensor '", key, "' dtype mismatch");
    TORCH_CHECK(t.is_contiguous(), "Tensor '", key, "' must be contiguous");
    return t.data_ptr<T>();
}

template <typename T>
const T* req_obstacle_ptr(const py::dict& d, const char* key, int dev_idx) {
    // Structured obstacle PODs are exported as contiguous uint8 tensors so
    // Python/NumPy and CUDA share the exact ABI bytes without dtype aliases.
    at::Tensor t = get_tensor(d, key);
    TORCH_CHECK(t.is_cuda(), "Tensor '", key, "' must be on CUDA");
    TORCH_CHECK(t.get_device() == dev_idx, "Tensor '", key, "' device mismatch");
    TORCH_CHECK(t.scalar_type() == at::kByte, "Tensor '", key, "' must be uint8 ABI storage");
    TORCH_CHECK(t.is_contiguous(), "Tensor '", key, "' must be contiguous");
    TORCH_CHECK((reinterpret_cast<uintptr_t>(t.data_ptr<uint8_t>()) % alignof(T)) == 0,
                "Tensor '", key, "' is not ABI aligned");
    return reinterpret_cast<const T*>(t.data_ptr<uint8_t>());
}

template <typename T>
T* req_obstacle_mut_ptr(const py::dict& d, const char* key, int dev_idx) {
    return const_cast<T*>(req_obstacle_ptr<T>(d, key, dev_idx));
}

const int32_t* req_strided_i32_1d(
    const py::dict& d,
    const char* key,
    int dev_idx,
    int32_t envs,
    int64_t& out_stride
) {
    at::Tensor t = get_tensor(d, key);
    TORCH_CHECK(t.is_cuda(), "Tensor '", key, "' must be on CUDA");
    TORCH_CHECK(t.get_device() == dev_idx, "Tensor '", key, "' device mismatch");
    TORCH_CHECK(t.scalar_type() == at::kInt, "Tensor '", key, "' must be int32");
    TORCH_CHECK(t.dim() == 1, "Tensor '", key, "' must be 1D");
    if (t.size(0) == 1) {
        out_stride = 0;
    } else {
        TORCH_CHECK(t.size(0) >= envs, "Tensor '", key, "' size(0) < envs");
        out_stride = t.stride(0);
    }
    return t.data_ptr<int32_t>();
}

template <typename T>
T dict_val(const py::dict& d, const char* key) {
    TORCH_CHECK(d.contains(key), "KartCudaContext missing scalar key: ", key);
    return d[key].cast<T>();
}

void collect_dict_tensors(const py::dict& d, std::vector<at::Tensor>& out) {
    for (auto item : d) {
        if (py::isinstance<at::Tensor>(item.second)) {
            at::Tensor t = item.second.cast<at::Tensor>();
            if (t.defined()) {
                out.push_back(std::move(t));
            }
        }
    }
}

}  // namespace

class KartCudaContext {
public:
    KartCudaContext(
        const py::dict& scene_d,
        const py::dict& route_d,
        const py::dict& cfg_d,
        const py::dict& env_d
    ) {
        bind_all(scene_d, route_d, cfg_d, env_d);
    }

    void bind_all(
        const py::dict& scene_d,
        const py::dict& route_d,
        const py::dict& cfg_d,
        const py::dict& env_d
    ) {
        at::Tensor pos_t = get_tensor(env_d, "pos");
        TORCH_CHECK(pos_t.is_cuda(), "env.pos must be a CUDA tensor");
        device_index_ = pos_t.get_device();

        cfg_.envs = dict_val<int32_t>(cfg_d, "envs");
        cfg_.substeps_per_tick = dict_val<int32_t>(cfg_d, "substeps_per_tick");
        cfg_.repeat = dict_val<int32_t>(cfg_d, "repeat");
        cfg_.tick_ms = dict_val<int32_t>(cfg_d, "tick_ms");
        cfg_.slot_cap = dict_val<int32_t>(cfg_d, "slot_cap");
        cfg_.env_laps = dict_val<int32_t>(cfg_d, "env_laps");
        cfg_.anim_max_state = dict_val<int32_t>(cfg_d, "anim_max_state");

        cfg_.substep_dt = dict_val<float>(cfg_d, "substep_dt");
        cfg_.raw_half_w = dict_val<float>(cfg_d, "raw_half_w");
        cfg_.raw_half_l = dict_val<float>(cfg_d, "raw_half_l");
        cfg_.raw_h = dict_val<float>(cfg_d, "raw_h");
        cfg_.scale_x = dict_val<float>(cfg_d, "scale_x");
        cfg_.scale_y = dict_val<float>(cfg_d, "scale_y");
        cfg_.wheel_pos = dict_val<float>(cfg_d, "wheel_pos");
        cfg_.obb_voff = dict_val<float>(cfg_d, "obb_voff");
        cfg_.obb_hx = dict_val<float>(cfg_d, "obb_hx");
        cfg_.obb_hy = dict_val<float>(cfg_d, "obb_hy");
        cfg_.obb_hz = dict_val<float>(cfg_d, "obb_hz");

        cfg_.drift_max_gauge = dict_val<float>(cfg_d, "drift_max_gauge");
        cfg_.drift_boost_tick = dict_val<float>(cfg_d, "drift_boost_tick");
        cfg_.normal_booster_time = dict_val<float>(cfg_d, "normal_booster_time");
        cfg_.team_booster_time = dict_val<float>(cfg_d, "team_booster_time");
        cfg_.start_booster_time = dict_val<float>(cfg_d, "start_booster_time");
        cfg_.inst_gauge_len = dict_val<float>(cfg_d, "inst_gauge_len");
        cfg_.inst_min_usable = dict_val<float>(cfg_d, "inst_min_usable");
        cfg_.inst_cooldown_u32 = dict_val<uint32_t>(cfg_d, "inst_cooldown_u32");
        cfg_.inst_min_vel_loss = dict_val<float>(cfg_d, "inst_min_vel_loss");
        cfg_.charge_wall = dict_val<float>(cfg_d, "charge_wall");
        cfg_.charge_wall_added = dict_val<float>(cfg_d, "charge_wall_added");
        cfg_.charger_use_count_u32 = dict_val<uint32_t>(cfg_d, "charger_use_count_u32");
        cfg_.charger_use_time = dict_val<float>(cfg_d, "charger_use_time");
        cfg_.dual_trans_low = dict_val<float>(cfg_d, "dual_trans_low");
        cfg_.dual_tick_min = dict_val<float>(cfg_d, "dual_tick_min");
        cfg_.dual_tick_max = dict_val<float>(cfg_d, "dual_tick_max");
        cfg_.wall_coll_cooldown_u32 = dict_val<uint32_t>(cfg_d, "wall_coll_cooldown_u32");
        cfg_.wall_max_loss = dict_val<float>(cfg_d, "wall_max_loss");
        cfg_.wall_min_loss = dict_val<float>(cfg_d, "wall_min_loss");
        cfg_.auto_charge_low_vis = dict_val<double>(cfg_d, "auto_charge_low_vis");
        cfg_.transform_time_vis = dict_val<double>(cfg_d, "transform_time_vis");
        cfg_.shortcut_reward = dict_val<double>(cfg_d, "shortcut_reward");
        cfg_.shortcut_penalty = dict_val<double>(cfg_d, "shortcut_penalty");

        cfg_.item_mode = dict_val<bool>(cfg_d, "item_mode") ? 1u : 0u;
        cfg_.team_booster = dict_val<bool>(cfg_d, "team_booster") ? 1u : 0u;
        cfg_.team_direct = dict_val<bool>(cfg_d, "team_direct") ? 1u : 0u;
        cfg_.grip_mode = dict_val<bool>(cfg_d, "grip_mode") ? 1u : 0u;
        cfg_.dual_enabled = dict_val<bool>(cfg_d, "dual_enabled") ? 1u : 0u;
        cfg_.dual_auto = dict_val<bool>(cfg_d, "dual_auto") ? 1u : 0u;
        cfg_.dual_auto_arm = dict_val<bool>(cfg_d, "dual_auto_arm") ? 1u : 0u;
        cfg_.transform_auto = dict_val<bool>(cfg_d, "transform_auto") ? 1u : 0u;
        cfg_.js_parity = dict_val<bool>(cfg_d, "js_parity") ? 1u : 0u;
        cfg_.zero_drop_v8 = dict_val<bool>(cfg_d, "zero_drop_v8") ? 1u : 0u;

        // SceneView
        scene_.t_a = req_const_ptr<float>(scene_d, "t_a", at::kFloat, device_index_);
        scene_.t_b = req_const_ptr<float>(scene_d, "t_b", at::kFloat, device_index_);
        scene_.t_c = req_const_ptr<float>(scene_d, "t_c", at::kFloat, device_index_);
        scene_.t_ab = req_const_ptr<float>(scene_d, "t_ab", at::kFloat, device_index_);
        scene_.t_ac = req_const_ptr<float>(scene_d, "t_ac", at::kFloat, device_index_);
        scene_.t_ny = req_const_ptr<float>(scene_d, "t_ny", at::kFloat, device_index_);
        scene_.t_miny = req_const_ptr<float>(scene_d, "t_miny", at::kFloat, device_index_);
        scene_.t_maxy = req_const_ptr<float>(scene_d, "t_maxy", at::kFloat, device_index_);
        scene_.t_normal = req_const_ptr<float>(scene_d, "t_normal", at::kFloat, device_index_);
        scene_.t_surface = req_const_ptr<int32_t>(scene_d, "t_surface", at::kInt, device_index_);
        scene_.t_factor = req_const_ptr<float>(scene_d, "t_factor", at::kFloat, device_index_);
        scene_.t_rail = req_const_ptr<int32_t>(scene_d, "t_rail", at::kInt, device_index_);
        scene_.t_aux = req_const_ptr<float>(scene_d, "t_aux", at::kFloat, device_index_);
        scene_.t_rc_id = req_const_ptr<int32_t>(scene_d, "t_rc_id", at::kInt, device_index_);
        scene_.t_rc_kind = req_const_ptr<int32_t>(scene_d, "t_rc_kind", at::kInt, device_index_);
        scene_.t_rc_params = req_const_ptr<float>(scene_d, "t_rc_params", at::kFloat, device_index_);
        scene_.grid_off = req_const_ptr<int32_t>(scene_d, "grid_off", at::kInt, device_index_);
        scene_.grid_items = req_const_ptr<int32_t>(scene_d, "grid_items", at::kInt, device_index_);
        scene_.floor_grid_off = req_const_ptr<int32_t>(scene_d, "floor_grid_off", at::kInt, device_index_);
        scene_.floor_grid_items = req_const_ptr<int32_t>(scene_d, "floor_grid_items", at::kInt, device_index_);
        const float* tf0 = req_const_ptr<float>(scene_d, "tri_f4_0", at::kFloat, device_index_);
        const float* tf1 = req_const_ptr<float>(scene_d, "tri_f4_1", at::kFloat, device_index_);
        const float* tf2 = req_const_ptr<float>(scene_d, "tri_f4_2", at::kFloat, device_index_);
        TORCH_CHECK((reinterpret_cast<uintptr_t>(tf0) % alignof(float4)) == 0, "tri_f4_0 must be 16-byte aligned");
        TORCH_CHECK((reinterpret_cast<uintptr_t>(tf1) % alignof(float4)) == 0, "tri_f4_1 must be 16-byte aligned");
        TORCH_CHECK((reinterpret_cast<uintptr_t>(tf2) % alignof(float4)) == 0, "tri_f4_2 must be 16-byte aligned");
        scene_.tri_f4_0 = reinterpret_cast<const float4*>(tf0);
        scene_.tri_f4_1 = reinterpret_cast<const float4*>(tf1);
        scene_.tri_f4_2 = reinterpret_cast<const float4*>(tf2);
        const float* otf0 = req_const_ptr<float>(scene_d, "obb_tri_f4_0", at::kFloat, device_index_);
        const float* otf1 = req_const_ptr<float>(scene_d, "obb_tri_f4_1", at::kFloat, device_index_);
        const float* otf2 = req_const_ptr<float>(scene_d, "obb_tri_f4_2", at::kFloat, device_index_);
        TORCH_CHECK((reinterpret_cast<uintptr_t>(otf0) % alignof(float4)) == 0, "obb_tri_f4_0 must be 16-byte aligned");
        TORCH_CHECK((reinterpret_cast<uintptr_t>(otf1) % alignof(float4)) == 0, "obb_tri_f4_1 must be 16-byte aligned");
        TORCH_CHECK((reinterpret_cast<uintptr_t>(otf2) % alignof(float4)) == 0, "obb_tri_f4_2 must be 16-byte aligned");
        scene_.obb_tri_f4_0 = reinterpret_cast<const float4*>(otf0);
        scene_.obb_tri_f4_1 = reinterpret_cast<const float4*>(otf1);
        scene_.obb_tri_f4_2 = reinterpret_cast<const float4*>(otf2);
        scene_.cell_min_y = req_const_ptr<float>(scene_d, "cell_min_y", at::kFloat, device_index_);
        scene_.cell_max_y = req_const_ptr<float>(scene_d, "cell_max_y", at::kFloat, device_index_);
        scene_.gx0 = dict_val<int32_t>(scene_d, "gx0");
        scene_.gy0 = dict_val<int32_t>(scene_d, "gy0");
        scene_.gw = dict_val<int32_t>(scene_d, "gw");
        scene_.gh = dict_val<int32_t>(scene_d, "gh");
        scene_.ntri = dict_val<int32_t>(scene_d, "ntri");
        scene_.cell_max = dict_val<int32_t>(scene_d, "cell_max");
        const auto physics_version = dict_val<int32_t>(scene_d, "physics_version");
        TORCH_CHECK(physics_version == 1 || physics_version == 2, "unsupported physicsVersion");
        scene_.physics_version = static_cast<uint8_t>(physics_version);
        scene_.has_special = dict_val<bool>(scene_d, "has_special") ? 1u : 0u;
        scene_.has_consumers = dict_val<bool>(scene_d, "has_consumers") ? 1u : 0u;
        // Optional dynamic-obstacle ABI.  Absence is the legacy static-track
        // contract and deliberately leaves the descriptor zeroed.
        scene_.has_obstacles = scene_d.contains("obs_enabled") &&
            dict_val<bool>(scene_d, "obs_enabled") ? 1u : 0u;
        if (scene_.has_obstacles != 0u) {
            auto& o = scene_.obstacles_scene;
            o.abi_version = dict_val<uint32_t>(scene_d, "obs_abi_version");
            o.support_flags = dict_val<uint32_t>(scene_d, "obs_support_flags");
            o.num_models = dict_val<int32_t>(scene_d, "obs_num_models");
            o.num_nodes = dict_val<int32_t>(scene_d, "obs_num_nodes");
            o.num_prs_tracks = dict_val<int32_t>(scene_d, "obs_num_prs_tracks");
            o.num_bindings = dict_val<int32_t>(scene_d, "obs_num_bindings");
            o.max_committed_tris = dict_val<int32_t>(scene_d, "obs_max_committed_tris");
            o.prs_f64_pool_len = dict_val<int32_t>(scene_d, "obs_prs_f64_pool_len");
            o.models = req_obstacle_ptr<kart_gpu::obstacles::ObstacleModelABI>(scene_d, "obs_models", device_index_);
            o.nodes = req_obstacle_ptr<kart_gpu::obstacles::ObstacleNodeABI>(scene_d, "obs_nodes", device_index_);
            o.prs_tracks = req_obstacle_ptr<kart_gpu::obstacles::PrsTrackABI>(scene_d, "obs_prs_tracks", device_index_);
            o.bindings = req_obstacle_ptr<kart_gpu::obstacles::ObstacleBindingABI>(scene_d, "obs_bindings", device_index_);
            o.prs_f64_pool = req_const_ptr<double>(scene_d, "obs_prs_f64_pool", at::kDouble, device_index_);
            o.num_pad_consumers = dict_val<int32_t>(scene_d, "obs_num_pad_consumers");
            o.num_static_tri_pad_map = dict_val<int32_t>(scene_d, "obs_num_static_tri_pad_map");
            o.pad_consumers = req_obstacle_ptr<kart_gpu::obstacles::PadConsumerABI>(scene_d, "obs_pad_consumers", device_index_);
            o.static_tri_to_pad = req_const_ptr<int32_t>(scene_d, "obs_static_tri_to_pad", at::kInt, device_index_);
            o.num_rail_configs = dict_val<int32_t>(scene_d, "obs_num_rail_configs");
            o.default_rail_cfg_idx = dict_val<int32_t>(scene_d, "obs_default_rail_cfg_idx");
            o.has_rail_capture_dist = dict_val<int32_t>(scene_d, "obs_has_rail_capture_dist");
            o.num_rail_sections = dict_val<int32_t>(scene_d, "obs_num_rail_sections");
            o.num_rail_frames = dict_val<int32_t>(scene_d, "obs_num_rail_frames");
            o.num_rail_out_edges = dict_val<int32_t>(scene_d, "obs_num_rail_out_edges");
            o.num_rail_in_edges = dict_val<int32_t>(scene_d, "obs_num_rail_in_edges");
            o.first_section = dict_val<int32_t>(scene_d, "obs_first_section");
            o.rail_capture_distance = dict_val<double>(scene_d, "obs_rail_capture_distance");
            o.rail_configs = req_obstacle_ptr<kart_gpu::obstacles::RailConfigABI>(scene_d, "obs_rail_configs", device_index_);
            o.rail_sections = req_obstacle_ptr<kart_gpu::obstacles::RailSectionABI>(scene_d, "obs_rail_sections", device_index_);
            o.rail_frames = req_obstacle_ptr<kart_gpu::obstacles::RailFrameABI>(scene_d, "obs_rail_frames", device_index_);
            o.rail_out_edges = req_obstacle_ptr<kart_gpu::obstacles::RailEdgeABI>(scene_d, "obs_rail_out_edges", device_index_);
            o.rail_in_edges = req_obstacle_ptr<kart_gpu::obstacles::RailEdgeABI>(scene_d, "obs_rail_in_edges", device_index_);
            o.num_triggers = dict_val<int32_t>(scene_d, "obs_num_triggers");
            o.num_trigger_bindings = dict_val<int32_t>(scene_d, "obs_num_trigger_bindings");
            o.num_trigger_points = dict_val<int32_t>(scene_d, "obs_num_trigger_points");
            o.triggers = req_obstacle_ptr<kart_gpu::obstacles::DynamicTriggerABI>(scene_d, "obs_triggers", device_index_);
            o.trigger_bindings = req_obstacle_ptr<kart_gpu::obstacles::ObstacleBindingABI>(scene_d, "obs_trigger_bindings", device_index_);
            o.trigger_points = req_obstacle_ptr<kart_gpu::obstacles::TriggerPointABI>(scene_d, "obs_trigger_points", device_index_);
            o.has_warpnext = dict_val<int32_t>(scene_d, "obs_has_warpnext");
            o.num_hazards = dict_val<int32_t>(scene_d, "obs_num_hazards");
            o.num_hazard_nodes = dict_val<int32_t>(scene_d, "obs_num_hazard_nodes");
            o.race_mode = dict_val<int32_t>(scene_d, "obs_race_mode");
            o.hazards = o.num_hazards > 0 ? req_obstacle_ptr<kart_gpu::obstacles::HazardDescriptorABI>(scene_d, "obs_hazards", device_index_) : nullptr;
            o.warp_config = req_obstacle_ptr<kart_gpu::obstacles::KartWarpConfig>(scene_d, "obs_warp_config", device_index_);
            o.warp_sections = req_obstacle_ptr<kart_gpu::obstacles::KartWarpSectionTarget>(scene_d, "obs_warp_sections", device_index_);
            o.num_moving_road_groups = dict_val<int32_t>(scene_d, "obs_num_moving_road_groups");
            o.num_moving_road_triangles = dict_val<int32_t>(scene_d, "obs_num_moving_road_triangles");
            o.moving_road_groups = req_obstacle_ptr<kart_gpu::obstacles::MovingRoadGroupABI>(scene_d, "obs_moving_road_groups", device_index_);
            o.moving_road_triangles = req_obstacle_ptr<kart_gpu::obstacles::MovingRoadTriangleABI>(scene_d, "obs_moving_road_triangles", device_index_);
        }

        // RouteView
        route_.n_sections = dict_val<int32_t>(route_d, "n_sections");
        route_.first_sec = dict_val<int32_t>(route_d, "first_sec");
        route_.lap_target = dict_val<int32_t>(route_d, "lap_target");
        route_.sec_len = req_const_ptr<float>(route_d, "sec_len", at::kFloat, device_index_);
        route_.out_start = req_const_ptr<int32_t>(route_d, "out_start", at::kInt, device_index_);
        route_.out_to = req_const_ptr<int32_t>(route_d, "out_to", at::kInt, device_index_);
        route_.out_final = req_const_ptr<int32_t>(route_d, "out_final", at::kInt, device_index_);
        route_.out_norm = req_const_ptr<float>(route_d, "out_norm", at::kFloat, device_index_);
        route_.out_tri = req_const_ptr<float>(route_d, "out_tri", at::kFloat, device_index_);
        route_.in_start = req_const_ptr<int32_t>(route_d, "in_start", at::kInt, device_index_);
        route_.in_from = req_const_ptr<int32_t>(route_d, "in_from", at::kInt, device_index_);
        route_.in_norm = req_const_ptr<float>(route_d, "in_norm", at::kFloat, device_index_);
        route_.in_tri = req_const_ptr<float>(route_d, "in_tri", at::kFloat, device_index_);
        route_.frame_start = req_const_ptr<int32_t>(route_d, "frame_start", at::kInt, device_index_);
        route_.frame_pos = req_const_ptr<float>(route_d, "frame_pos", at::kFloat, device_index_);
        route_.frame_fwd = req_const_ptr<float>(route_d, "frame_fwd", at::kFloat, device_index_);
        route_.frame_up = req_const_ptr<float>(route_d, "frame_up", at::kFloat, device_index_);
        route_.frame_prefix = req_const_ptr<float>(route_d, "frame_prefix", at::kFloat, device_index_);
        route_.gate_out_c = req_const_ptr<double>(route_d, "gate_out_c", at::kDouble, device_index_);
        route_.gate_out_n = req_const_ptr<double>(route_d, "gate_out_n", at::kDouble, device_index_);
        route_.next_sec = req_const_ptr<int32_t>(route_d, "next_sec", at::kInt, device_index_);
        route_.chord = req_const_ptr<double>(route_d, "chord", at::kDouble, device_index_);
        route_.progress_metres = req_const_ptr<double>(route_d, "progress_metres", at::kDouble, device_index_);
        route_.branch_start = req_const_ptr<int32_t>(route_d, "branch_start", at::kInt, device_index_);
        route_.branch_exits = req_const_ptr<int32_t>(route_d, "branch_exits", at::kInt, device_index_);
        route_.shortcut_pref = req_const_ptr<int32_t>(route_d, "shortcut_pref", at::kInt, device_index_);
        route_.has_branch = dict_val<bool>(route_d, "has_branch") ? 1u : 0u;

        // EnvView (n_pack / f_pack are 2D SoA with stride(1) == 1)
        at::Tensor np_t = get_tensor(env_d, "n_pack");
        at::Tensor fp_t = get_tensor(env_d, "f_pack");
        TORCH_CHECK(np_t.is_cuda() && np_t.scalar_type() == at::kFloat && np_t.dim() == 2, "Invalid n_pack");
        TORCH_CHECK(fp_t.is_cuda() && fp_t.scalar_type() == at::kFloat && fp_t.dim() == 2, "Invalid f_pack");
        TORCH_CHECK(np_t.stride(1) == 1 && fp_t.stride(1) == 1, "n_pack/f_pack must have stride(1) == 1");
        TORCH_CHECK(np_t.stride(0) == fp_t.stride(0), "n_pack and f_pack stride(0) mismatch");
        cfg_.stride_env = static_cast<int32_t>(np_t.stride(0));
        env_.n_pack = np_t.data_ptr<float>();
        env_.f_pack = fp_t.data_ptr<float>();

        env_.pos = req_mut_ptr<float>(env_d, "pos", at::kFloat, device_index_);
        env_.pos_lo = req_mut_ptr<double>(env_d, "pos_lo", at::kDouble, device_index_);
        env_.vel = req_mut_ptr<float>(env_d, "vel", at::kFloat, device_index_);
        env_.vel_lo = req_mut_ptr<double>(env_d, "vel_lo", at::kDouble, device_index_);
        env_.ang = req_mut_ptr<float>(env_d, "ang", at::kFloat, device_index_);
        env_.right = req_mut_ptr<float>(env_d, "right", at::kFloat, device_index_);
        env_.forward = req_mut_ptr<float>(env_d, "forward", at::kFloat, device_index_);
        env_.up = req_mut_ptr<float>(env_d, "up", at::kFloat, device_index_);

        env_.hit = req_mut_ptr<float>(env_d, "hit", at::kFloat, device_index_);
        env_.normals = req_mut_ptr<float>(env_d, "normals", at::kFloat, device_index_);
        env_.comp = req_mut_ptr<float>(env_d, "comp", at::kFloat, device_index_);
        env_.delta = req_mut_ptr<float>(env_d, "delta", at::kFloat, device_index_);
        env_.avg_n = req_mut_ptr<float>(env_d, "avg_n", at::kFloat, device_index_);
        env_.sv = req_mut_ptr<float>(env_d, "sv", at::kFloat, device_index_);
        env_.aux = req_mut_ptr<float>(env_d, "aux", at::kFloat, device_index_);
        env_.grounded = req_mut_ptr<float>(env_d, "grounded", at::kFloat, device_index_);
        env_.obstacle = req_mut_ptr<float>(env_d, "obstacle", at::kFloat, device_index_);
        env_.surface = req_mut_ptr<int32_t>(env_d, "surface", at::kInt, device_index_);
        env_.road_factor = req_mut_ptr<float>(env_d, "road_factor", at::kFloat, device_index_);
        env_.rail = req_mut_ptr<float>(env_d, "rail", at::kFloat, device_index_);
        env_.rail_id = req_mut_ptr<int32_t>(env_d, "rail_id", at::kInt, device_index_);
        env_.rc_id = req_mut_ptr<int32_t>(env_d, "rc_id", at::kInt, device_index_);

        env_.gravity = req_mut_ptr<float>(env_d, "gravity", at::kFloat, device_index_);
        env_.special_n = req_mut_ptr<float>(env_d, "special_n", at::kFloat, device_index_);
        env_.staged_f = req_mut_ptr<float>(env_d, "staged_f", at::kFloat, device_index_);
        env_.staged_t = req_mut_ptr<float>(env_d, "staged_t", at::kFloat, device_index_);
        env_.force = req_mut_ptr<float>(env_d, "force", at::kFloat, device_index_);
        env_.torque = req_mut_ptr<float>(env_d, "torque", at::kFloat, device_index_);
        env_.extra = req_const_ptr<float>(env_d, "extra", at::kFloat, device_index_);

        env_.now_i = req_mut_ptr<int64_t>(env_d, "now_i", at::kLong, device_index_);
        env_.moto_i = req_mut_ptr<int64_t>(env_d, "moto_i", at::kLong, device_index_);
        env_.fwd_in = req_mut_ptr<float>(env_d, "fwd_in", at::kFloat, device_index_);
        env_.rev_in = req_mut_ptr<float>(env_d, "rev_in", at::kFloat, device_index_);
        env_.raw_steer = req_mut_ptr<float>(env_d, "raw_steer", at::kFloat, device_index_);
        env_.inverted = req_mut_ptr<float>(env_d, "inverted", at::kFloat, device_index_);

        env_.visual_mode = req_strided_i32_1d(env_d, "visual_mode", device_index_, cfg_.envs, cfg_.visual_mode_stride);
        env_.mode0 = req_strided_i32_1d(env_d, "mode0", device_index_, cfg_.envs, cfg_.mode0_stride);
        env_.item_mode_t = req_strided_i32_1d(env_d, "item_mode_t", device_index_, cfg_.envs, cfg_.item_mode_stride);
        env_.substep_consts = req_const_ptr<float>(env_d, "substep_consts", at::kFloat, device_index_);
        {
            at::Tensor sc_t = get_tensor(env_d, "substep_consts").to(at::kCPU, at::kFloat).contiguous();
            const float* sc_ptr = sc_t.data_ptr<float>();
            const int64_t n_copy = std::min<int64_t>(45, sc_t.numel());
            for (int64_t i = 0; i < 45; ++i) {
                cfg_.substep_consts[i] = (i < n_copy) ? sc_ptr[i] : 0.0f;
            }
        }

        env_.fresh_vec = req_const_ptr<float>(env_d, "fresh_vec", at::kFloat, device_index_);
        env_.fresh_num = req_const_ptr<float>(env_d, "fresh_num", at::kFloat, device_index_);
        env_.fresh_flg = req_const_ptr<float>(env_d, "fresh_flg", at::kFloat, device_index_);
        env_.anim_has_clip = req_const_ptr<int32_t>(env_d, "anim_has_clip", at::kInt, device_index_);
        env_.anim_dur = req_const_ptr<double>(env_d, "anim_dur", at::kDouble, device_index_);
        env_.anim_next = req_const_ptr<int32_t>(env_d, "anim_next", at::kInt, device_index_);

        env_.held_keys = req_mut_ptr<int32_t>(env_d, "held_keys", at::kInt, device_index_);
        env_.ordered_held = req_mut_ptr<int32_t>(env_d, "ordered_held", at::kInt, device_index_);
        env_.ordered_rescues = req_mut_ptr<int32_t>(env_d, "ordered_rescues", at::kInt, device_index_);
        env_.ordered_valid = req_mut_ptr<int32_t>(env_d, "ordered_valid", at::kInt, device_index_);
        env_.ordered_acc_meta = req_mut_ptr<int32_t>(env_d, "ordered_acc_meta", at::kInt, device_index_);
        env_.ordered_tacho_ms = req_mut_ptr<double>(env_d, "ordered_tacho_ms", at::kDouble, device_index_);
        env_.want_keys = req_mut_ptr<int32_t>(env_d, "want_keys", at::kInt, device_index_);
        env_.decoded = req_mut_ptr<int32_t>(env_d, "decoded", at::kInt, device_index_);
        env_.acc_i32 = req_mut_ptr<int32_t>(env_d, "acc_i32", at::kInt, device_index_);
        env_.drift_time = req_mut_ptr<float>(env_d, "drift_time", at::kFloat, device_index_);
        env_.drift_dir = req_mut_ptr<int32_t>(env_d, "drift_dir", at::kInt, device_index_);
        env_.speed_slots = req_mut_ptr<int32_t>(env_d, "speed_slots", at::kInt, device_index_);
        env_.slot_dis = req_mut_ptr<int32_t>(env_d, "slot_dis", at::kInt, device_index_);
        env_.nitro = req_mut_ptr<int32_t>(env_d, "nitro", at::kInt, device_index_);
        env_.team_q = req_mut_ptr<float>(env_d, "team_q", at::kFloat, device_index_);
        env_.team_q_len = req_mut_ptr<int32_t>(env_d, "team_q_len", at::kInt, device_index_);
        env_.team_win_end = req_mut_ptr<double>(env_d, "team_win_end", at::kDouble, device_index_);

        env_.anim_state = req_mut_ptr<int32_t>(env_d, "anim_state", at::kInt, device_index_);
        env_.anim_entered = req_mut_ptr<double>(env_d, "anim_entered", at::kDouble, device_index_);
        env_.anim_override = req_mut_ptr<double>(env_d, "anim_override", at::kDouble, device_index_);
        env_.anim_last_ps = req_mut_ptr<float>(env_d, "anim_last_ps", at::kFloat, device_index_);

        env_.saved_accel = req_mut_ptr<float>(env_d, "saved_accel", at::kFloat, device_index_);
        env_.saved_drag = req_mut_ptr<float>(env_d, "saved_drag", at::kFloat, device_index_);

        env_.last_pos = req_mut_ptr<float>(env_d, "last_pos", at::kFloat, device_index_);
        env_.route_sec = req_mut_ptr<int32_t>(env_d, "route_sec", at::kInt, device_index_);
        env_.route_lap = req_mut_ptr<int32_t>(env_d, "route_lap", at::kInt, device_index_);
        env_.route_local = req_mut_ptr<float>(env_d, "route_local", at::kFloat, device_index_);
        env_.route_comp = req_mut_ptr<float>(env_d, "route_comp", at::kFloat, device_index_);
        env_.route_dist = req_mut_ptr<float>(env_d, "route_dist", at::kFloat, device_index_);

        env_.rl_sec = req_mut_ptr<int32_t>(env_d, "rl_sec", at::kInt, device_index_);
        env_.rl_base = req_mut_ptr<double>(env_d, "rl_base", at::kDouble, device_index_);
        env_.sec_before = req_mut_ptr<int32_t>(env_d, "sec_before", at::kInt, device_index_);
        env_.steps = req_mut_ptr<int32_t>(env_d, "steps", at::kInt, device_index_);
        env_.wall_flag = req_mut_ptr<int32_t>(env_d, "wall_flag", at::kInt, device_index_);
        env_.official = req_const_ptr<int32_t>(env_d, "official", at::kInt, device_index_);
        env_.prev_act = req_mut_ptr<float>(env_d, "prev_act", at::kFloat, device_index_);

        env_.now_ms = req_mut_ptr<double>(env_d, "now_ms", at::kDouble, device_index_);
        env_.start_at = req_const_ptr<double>(env_d, "start_at", at::kDouble, device_index_);
        env_.race_ms = req_mut_ptr<float>(env_d, "race_ms", at::kFloat, device_index_);
        env_.charger_exp = req_mut_ptr<double>(env_d, "charger_exp", at::kDouble, device_index_);
        env_.low_spd_at = req_mut_ptr<double>(env_d, "low_spd_at", at::kDouble, device_index_);

        env_.shortcut_bonus = req_mut_ptr<double>(env_d, "shortcut_bonus", at::kDouble, device_index_);
        env_.shortcut_awarded = req_mut_ptr<int64_t>(env_d, "shortcut_awarded", at::kLong, device_index_);
        env_.shortcut_base_lap = req_const_ptr<int32_t>(env_d, "shortcut_base_lap", at::kInt, device_index_);
        env_.shortcut_choices = req_mut_ptr<int32_t>(env_d, "shortcut_choices", at::kInt, device_index_);
        env_.shortcut_entries = req_mut_ptr<int32_t>(env_d, "shortcut_entries", at::kInt, device_index_);

        env_.rescues = req_mut_ptr<int32_t>(env_d, "rescues", at::kInt, device_index_);
        env_.rescue_grace = req_mut_ptr<int32_t>(env_d, "rescue_grace", at::kInt, device_index_);
        env_.act_active = req_mut_ptr<int32_t>(env_d, "act_active", at::kInt, device_index_);
        env_.ended = req_mut_ptr<int32_t>(env_d, "ended", at::kInt, device_index_);
        env_.dec_wall = req_mut_ptr<int32_t>(env_d, "dec_wall", at::kInt, device_index_);
        env_.dec_rescued = req_mut_ptr<int32_t>(env_d, "dec_rescued", at::kInt, device_index_);
        env_.dec_nitro_grants = req_mut_ptr<int32_t>(env_d, "dec_nitro_grants", at::kInt, device_index_);

        env_.macro_rdown_step = req_mut_ptr<int32_t>(env_d, "macro_rdown_step", at::kInt, device_index_);
        env_.macro_rdown_dir = req_mut_ptr<int32_t>(env_d, "macro_rdown_dir", at::kInt, device_index_);
        env_.k_running = req_mut_ptr<int32_t>(env_d, "k_running", at::kInt, device_index_);
        env_.k_pre_ps = req_mut_ptr<float>(env_d, "k_pre_ps", at::kFloat, device_index_);
        env_.k_acc_i32 = req_mut_ptr<int32_t>(env_d, "k_acc_i32", at::kInt, device_index_);
        env_.k_acc_f32 = req_mut_ptr<float>(env_d, "k_acc_f32", at::kFloat, device_index_);
        env_.has_obstacles = scene_.has_obstacles;
        if (env_.has_obstacles != 0u) {
            auto& o = env_.obstacles_env;
            o.num_envs = dict_val<int32_t>(env_d, "obs_num_envs");
            o.max_committed_tris = dict_val<int32_t>(env_d, "obs_max_committed_tris");
            o.node_matrices = req_obstacle_mut_ptr<double>(env_d, "obs_node_matrices", device_index_);
            o.prs_runtimes = req_obstacle_mut_ptr<kart_gpu::obstacles::PrsRuntimeABI>(env_d, "obs_prs_runtimes", device_index_);
            o.anim_states = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleAnimStateABI>(env_d, "obs_anim_states", device_index_);
            o.bind_states = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleBindStateABI>(env_d, "obs_bind_states", device_index_);
            o.current_tris = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleTriangleABI>(env_d, "obs_current_tris", device_index_);
            o.committed_tris = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleTriangleABI>(env_d, "obs_committed_tris", device_index_);
            o.committed_tri_count = req_mut_ptr<int32_t>(env_d, "obs_committed_tri_count", at::kInt, device_index_);
            o.paired_flag = req_mut_ptr<int32_t>(env_d, "obs_paired_flag", at::kInt, device_index_);
            o.has_pending_flag = req_mut_ptr<int32_t>(env_d, "obs_has_pending_flag", at::kInt, device_index_);
            o.pending_count = req_mut_ptr<int32_t>(env_d, "obs_pending_count", at::kInt, device_index_);
            o.pending_models = req_mut_ptr<int32_t>(env_d, "obs_pending_models", at::kInt, device_index_);
            o.rail_states = req_obstacle_mut_ptr<kart_gpu::obstacles::RailEnvStateABI>(env_d, "obs_rail_states", device_index_);
            o.trigger_states = req_obstacle_mut_ptr<kart_gpu::obstacles::TriggerEnvStateABI>(env_d, "obs_trigger_states", device_index_);
            o.trigger_bind_states = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleBindStateABI>(env_d, "obs_trigger_bind_states", device_index_);
            o.trigger_tris = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleTriangleABI>(env_d, "obs_trigger_tris", device_index_);
            o.warp_states = req_obstacle_mut_ptr<kart_gpu::obstacles::KartWarpRuntimeState>(env_d, "obs_warp_states", device_index_);
            o.moving_road_tris = req_obstacle_mut_ptr<kart_gpu::obstacles::ObstacleTriangleABI>(env_d, "obs_moving_road_tris", device_index_);
            o.moving_road_bind_states = req_obstacle_mut_ptr<kart_gpu::obstacles::MovingRoadRuntimeStateABI>(env_d, "obs_moving_road_bind_states", device_index_);
            o.moving_road_last_update_ms = req_mut_ptr<double>(env_d, "obs_moving_road_last_update_ms", at::kDouble, device_index_);
            o.hazard_states = dict_val<int32_t>(scene_d, "obs_num_hazards") > 0
                ? req_obstacle_mut_ptr<kart_gpu::obstacles::HazardEnvStateABI>(env_d, "obs_hazard_states", device_index_) : nullptr;
            o.prev_act = env_.prev_act;
            o.decoded = env_.decoded;
        }

        // Retain strong C++ at::Tensor refs for every bound raw device pointer so
        // Python-side GC or dict rebuilds can never leave scene_/route_/env_ dangling.
        std::vector<at::Tensor> next_pinned;
        next_pinned.reserve(
            static_cast<size_t>(scene_d.size()) +
            static_cast<size_t>(route_d.size()) +
            static_cast<size_t>(env_d.size())
        );
        collect_dict_tensors(scene_d, next_pinned);
        collect_dict_tensors(route_d, next_pinned);
        collect_dict_tensors(env_d, next_pinned);
        pinned_tensors_.swap(next_pinned);
    }

    void step_ordered_events(
        const at::Tensor& events, const at::Tensor& lengths,
        const c10::optional<at::Tensor>& active_mask, bool run_fast_tail, int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(cfg_.repeat == 1, "ordered events require repeat=1");
        TORCH_CHECK(events.is_cuda() && events.get_device() == device_index_ && events.scalar_type() == at::kInt && events.is_contiguous(), "events must be contiguous CUDA int32");
        TORCH_CHECK(events.dim() == 3 && events.size(0) == cfg_.envs && events.size(2) == 2 && events.size(1) >= 1 && events.size(1) <= 64, "events shape must be (B,E,2), 1<=E<=64");
        TORCH_CHECK(lengths.is_cuda() && lengths.get_device() == device_index_ && lengths.scalar_type() == at::kInt && lengths.is_contiguous() && lengths.dim() == 1 && lengths.size(0) == cfg_.envs, "lengths must be CUDA int32 (B,)");
        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_ && am.scalar_type() == at::kInt && am.is_contiguous() && am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask must be CUDA int32 (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }
        launch_kart_step_ordered_events(scene_, route_, cfg_, env_, events.data_ptr<int32_t>(),
            lengths.data_ptr<int32_t>(), static_cast<int32_t>(events.size(1)), act_ptr,
            run_fast_tail, block_threads, c10::cuda::getCurrentCUDAStream(device_index_).stream());
    }

    void step_want_keys(
        const at::Tensor& want_keys,
        const c10::optional<at::Tensor>& active_mask,
        bool run_fast_tail,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(want_keys.is_cuda() && want_keys.get_device() == device_index_, "want_keys must be on same CUDA device");
        TORCH_CHECK(want_keys.scalar_type() == at::kInt && want_keys.is_contiguous(), "want_keys must be contiguous int32");
        TORCH_CHECK(want_keys.dim() == 2 && want_keys.size(0) == cfg_.envs && want_keys.size(1) == 7, "want_keys shape must be (B, 7)");

        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_, "active_mask device mismatch");
            TORCH_CHECK(am.scalar_type() == at::kInt && am.is_contiguous(), "active_mask must be contiguous int32");
            TORCH_CHECK(am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask shape must be (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_step_want_keys(
            scene_, route_, cfg_, env_,
            want_keys.data_ptr<int32_t>(), act_ptr,
            run_fast_tail, block_threads, stream
        );
    }

    void rollout_want_keys_k(
        const at::Tensor& wk_seq_k,
        int32_t k_total,
        int32_t step_start,
        int32_t step_count,
        int32_t base_tick,
        const c10::optional<at::Tensor>& active_mask,
        bool init_accum,
        bool do_accum,
        bool deactivate_done,
        bool run_fast_tail,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(wk_seq_k.is_cuda() && wk_seq_k.get_device() == device_index_, "wk_seq_k device mismatch");
        TORCH_CHECK(wk_seq_k.scalar_type() == at::kByte && wk_seq_k.is_contiguous(), "wk_seq_k must be contiguous uint8");
        TORCH_CHECK(wk_seq_k.dim() == 3 && wk_seq_k.size(0) >= k_total && wk_seq_k.size(1) == cfg_.envs && wk_seq_k.size(2) == 7,
                    "wk_seq_k shape must be (>=K, B, 7)");

        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_, "active_mask device mismatch");
            TORCH_CHECK(am.scalar_type() == at::kInt && am.is_contiguous(), "active_mask must be contiguous int32");
            TORCH_CHECK(am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask shape must be (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_rollout_want_keys_k(
            scene_, route_, cfg_, env_,
            wk_seq_k.data_ptr<uint8_t>(),
            k_total, step_start, step_count, base_tick,
            act_ptr, init_accum, do_accum, deactivate_done, run_fast_tail,
            block_threads, stream
        );
    }

    void rollout_macro_k(
        const at::Tensor& macro_cfg,
        int32_t k_total,
        int32_t step_start,
        int32_t step_count,
        int32_t base_tick,
        int32_t base_seg_step,
        bool has_seed,
        float fin_prog,
        const c10::optional<at::Tensor>& seed_wk_k,
        const c10::optional<at::Tensor>& seed_shift,
        const c10::optional<at::Tensor>& record_wk_out,
        bool record_wk,
        const c10::optional<at::Tensor>& active_mask,
        bool init_accum,
        bool do_accum,
        bool deactivate_done,
        bool run_fast_tail,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(macro_cfg.is_cuda() && macro_cfg.get_device() == device_index_, "macro_cfg device mismatch");
        TORCH_CHECK(macro_cfg.scalar_type() == at::kFloat && macro_cfg.is_contiguous(), "macro_cfg must be contiguous float32");
        TORCH_CHECK(macro_cfg.dim() == 2 && macro_cfg.size(0) == cfg_.envs && macro_cfg.size(1) == 10,
                    "macro_cfg shape must be (B, 10)");

        const int32_t* seed_ptr = nullptr;
        int32_t seed_k_len = 0;
        if (has_seed) {
            TORCH_CHECK(seed_wk_k.has_value() && seed_wk_k->defined(), "has_seed=True requires seed_wk_k tensor");
            const at::Tensor& sk = *seed_wk_k;
            TORCH_CHECK(sk.is_cuda() && sk.get_device() == device_index_, "seed_wk_k device mismatch");
            TORCH_CHECK(sk.scalar_type() == at::kInt && sk.is_contiguous(), "seed_wk_k must be contiguous int32");
            TORCH_CHECK(sk.dim() == 2 && sk.size(0) >= 1 && sk.size(1) == 7, "seed_wk_k shape must be (>=1, 7)");
            seed_ptr = sk.data_ptr<int32_t>();
            seed_k_len = static_cast<int32_t>(sk.size(0));
        }

        const int32_t* shift_ptr = nullptr;
        if (seed_shift.has_value() && seed_shift->defined()) {
            const at::Tensor& ss = *seed_shift;
            TORCH_CHECK(ss.is_cuda() && ss.get_device() == device_index_, "seed_shift device mismatch");
            TORCH_CHECK(ss.scalar_type() == at::kInt && ss.is_contiguous(), "seed_shift must be contiguous int32");
            TORCH_CHECK(ss.dim() == 1 && ss.size(0) == cfg_.envs, "seed_shift shape must be (B,)");
            shift_ptr = ss.data_ptr<int32_t>();
        }

        uint8_t* rec_ptr = nullptr;
        if (record_wk) {
            TORCH_CHECK(record_wk_out.has_value() && record_wk_out->defined(), "record_wk=True requires record_wk_out tensor");
            const at::Tensor& rk = *record_wk_out;
            TORCH_CHECK(rk.is_cuda() && rk.get_device() == device_index_, "record_wk_out device mismatch");
            TORCH_CHECK(rk.scalar_type() == at::kByte && rk.is_contiguous(), "record_wk_out must be contiguous uint8");
            TORCH_CHECK(rk.dim() == 3 && rk.size(0) >= k_total && rk.size(1) == cfg_.envs && rk.size(2) == 7,
                        "record_wk_out shape must be (>=K, B, 7)");
            rec_ptr = rk.data_ptr<uint8_t>();
        }

        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_, "active_mask device mismatch");
            TORCH_CHECK(am.scalar_type() == at::kInt && am.is_contiguous(), "active_mask must be contiguous int32");
            TORCH_CHECK(am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask shape must be (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_rollout_macro_k(
            scene_, route_, cfg_, env_,
            macro_cfg.data_ptr<float>(),
            k_total, step_start, step_count, base_tick, base_seg_step,
            has_seed, fin_prog, seed_ptr, seed_k_len, shift_ptr, rec_ptr, record_wk,
            act_ptr, init_accum, do_accum, deactivate_done, run_fast_tail,
            block_threads, stream
        );
    }

    void post_tick_accum(
        const at::Tensor& tail_buf,
        int32_t base_tick,
        int32_t step_i,
        bool solver_fast,
        bool deactivate_done,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(tail_buf.is_cuda() && tail_buf.get_device() == device_index_, "tail_buf device mismatch");
        TORCH_CHECK(tail_buf.scalar_type() == at::kFloat && tail_buf.is_contiguous(), "tail_buf must be contiguous float32");
        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_post_tick_accum(
            cfg_, env_, tail_buf.data_ptr<float>(),
            base_tick, step_i, solver_fast, deactivate_done,
            block_threads, stream
        );
    }

    void query_v22_rays_fp32(
        const at::Tensor& origins,
        const at::Tensor& dirs,
        const at::Tensor& ranges,
        const at::Tensor& out_frac,
        int32_t block_threads,
        const c10::optional<at::Tensor>& env_mask
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(origins.is_cuda() && origins.get_device() == device_index_, "origins device mismatch");
        TORCH_CHECK(dirs.is_cuda() && dirs.get_device() == device_index_, "dirs device mismatch");
        TORCH_CHECK(ranges.is_cuda() && ranges.get_device() == device_index_, "ranges device mismatch");
        TORCH_CHECK(out_frac.is_cuda() && out_frac.get_device() == device_index_, "out_frac device mismatch");
        TORCH_CHECK(origins.scalar_type() == at::kFloat && origins.is_contiguous(), "origins must be contiguous float32");
        TORCH_CHECK(dirs.scalar_type() == at::kFloat && dirs.is_contiguous(), "dirs must be contiguous float32");
        TORCH_CHECK(ranges.scalar_type() == at::kFloat && ranges.is_contiguous(), "ranges must be contiguous float32");
        TORCH_CHECK(out_frac.scalar_type() == at::kFloat && out_frac.is_contiguous(), "out_frac must be contiguous float32");
        TORCH_CHECK(origins.dim() == 3 && origins.size(1) == 12 && origins.size(2) == 3,
                    "origins shape must be (B, 12, 3)");
        const int32_t num_envs = static_cast<int32_t>(origins.size(0));
        TORCH_CHECK(dirs.dim() == 3 && dirs.size(0) == num_envs && dirs.size(1) == 12 && dirs.size(2) == 3,
                    "dirs shape must be (B, 12, 3)");
        TORCH_CHECK(ranges.dim() == 1 && ranges.size(0) == 12, "ranges shape must be (12,)");
        TORCH_CHECK(out_frac.dim() == 2 && out_frac.size(0) == num_envs && out_frac.size(1) == 12,
                    "out_frac shape must be (B, 12)");
        const int32_t* mask_ptr = nullptr;
        if (env_mask.has_value() && env_mask->defined()) {
            const at::Tensor& em = *env_mask;
            TORCH_CHECK(em.is_cuda() && em.get_device() == device_index_, "env_mask device mismatch");
            TORCH_CHECK(em.scalar_type() == at::kInt && em.is_contiguous(), "env_mask must be contiguous int32");
            TORCH_CHECK(em.dim() == 1 && em.size(0) >= num_envs, "env_mask shape must be (>=B,)");
            mask_ptr = em.data_ptr<int32_t>();
        }
        if (num_envs <= 0) return;

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_query_v22_rays_fp32(
            scene_,
            origins.data_ptr<float>(),
            dirs.data_ptr<float>(),
            ranges.data_ptr<float>(),
            out_frac.data_ptr<float>(),
            mask_ptr,
            num_envs,
            block_threads,
            stream
        );
    }

    void step_v22_1x8ms(
        const at::Tensor& wk0,
        const at::Tensor& out_i32,
        const at::Tensor& out_f32,
        const c10::optional<at::Tensor>& active_mask,
        float heavy_wall_slam_kmh,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(wk0.is_cuda() && wk0.get_device() == device_index_ && wk0.is_contiguous(),
                    "wk0 must be contiguous CUDA tensor");
        TORCH_CHECK(wk0.dim() == 2 && wk0.size(0) == cfg_.envs && wk0.size(1) == 7,
                    "wk0 shape must be (B, 7)");
        const bool is_u8 = (wk0.scalar_type() == at::kByte);
        TORCH_CHECK(is_u8 || (wk0.scalar_type() == at::kInt), "wk0 must be uint8 or int32");

        TORCH_CHECK(out_i32.is_cuda() && out_i32.get_device() == device_index_ &&
                    out_i32.scalar_type() == at::kInt && out_i32.is_contiguous() &&
                    out_i32.dim() == 2 && out_i32.size(0) == cfg_.envs && out_i32.size(1) == 8,
                    "out_i32 must be contiguous CUDA int32 (B, 8)");
        TORCH_CHECK(out_f32.is_cuda() && out_f32.get_device() == device_index_ &&
                    out_f32.scalar_type() == at::kFloat && out_f32.is_contiguous() &&
                    out_f32.dim() == 2 && out_f32.size(0) == cfg_.envs && out_f32.size(1) == 4,
                    "out_f32 must be contiguous CUDA float32 (B, 4)");

        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_, "active_mask device mismatch");
            TORCH_CHECK(am.scalar_type() == at::kInt && am.is_contiguous(), "active_mask must be contiguous int32");
            TORCH_CHECK(am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask shape must be (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_v22_step_1x8ms(
            scene_, route_, cfg_, env_,
            is_u8 ? wk0.data_ptr<uint8_t>() : nullptr,
            is_u8 ? nullptr : wk0.data_ptr<int32_t>(),
            is_u8,
            act_ptr,
            heavy_wall_slam_kmh,
            out_i32.data_ptr<int32_t>(),
            out_f32.data_ptr<float>(),
            block_threads,
            stream
        );
    }

    void step_v22_2x8ms(
        const at::Tensor& wk0,
        const at::Tensor& wk1,
        const at::Tensor& out_i32,
        const at::Tensor& out_f32,
        const c10::optional<at::Tensor>& active_mask,
        float heavy_wall_slam_kmh,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(wk0.is_cuda() && wk0.get_device() == device_index_ && wk0.is_contiguous(),
                    "wk0 must be contiguous CUDA tensor");
        TORCH_CHECK(wk1.is_cuda() && wk1.get_device() == device_index_ && wk1.is_contiguous(),
                    "wk1 must be contiguous CUDA tensor");
        TORCH_CHECK(wk0.dim() == 2 && wk0.size(0) == cfg_.envs && wk0.size(1) == 7,
                    "wk0 shape must be (B, 7)");
        TORCH_CHECK(wk1.dim() == 2 && wk1.size(0) == cfg_.envs && wk1.size(1) == 7,
                    "wk1 shape must be (B, 7)");
        TORCH_CHECK(wk0.scalar_type() == wk1.scalar_type(), "wk0 and wk1 must have matching dtype");
        const bool is_u8 = (wk0.scalar_type() == at::kByte);
        TORCH_CHECK(is_u8 || (wk0.scalar_type() == at::kInt), "wk0/wk1 must be uint8 or int32");

        TORCH_CHECK(out_i32.is_cuda() && out_i32.get_device() == device_index_ &&
                    out_i32.scalar_type() == at::kInt && out_i32.is_contiguous() &&
                    out_i32.dim() == 2 && out_i32.size(0) == cfg_.envs && out_i32.size(1) == 8,
                    "out_i32 must be contiguous CUDA int32 (B, 8)");
        TORCH_CHECK(out_f32.is_cuda() && out_f32.get_device() == device_index_ &&
                    out_f32.scalar_type() == at::kFloat && out_f32.is_contiguous() &&
                    out_f32.dim() == 2 && out_f32.size(0) == cfg_.envs && out_f32.size(1) == 4,
                    "out_f32 must be contiguous CUDA float32 (B, 4)");

        const int32_t* act_ptr = nullptr;
        if (active_mask.has_value() && active_mask->defined()) {
            const at::Tensor& am = *active_mask;
            TORCH_CHECK(am.is_cuda() && am.get_device() == device_index_, "active_mask device mismatch");
            TORCH_CHECK(am.scalar_type() == at::kInt && am.is_contiguous(), "active_mask must be contiguous int32");
            TORCH_CHECK(am.dim() == 1 && am.size(0) == cfg_.envs, "active_mask shape must be (B,)");
            act_ptr = am.data_ptr<int32_t>();
        }

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_kart_v22_step_2x8ms(
            scene_, route_, cfg_, env_,
            is_u8 ? wk0.data_ptr<uint8_t>() : nullptr,
            is_u8 ? wk1.data_ptr<uint8_t>() : nullptr,
            is_u8 ? nullptr : wk0.data_ptr<int32_t>(),
            is_u8 ? nullptr : wk1.data_ptr<int32_t>(),
            is_u8,
            act_ptr,
            heavy_wall_slam_kmh,
            out_i32.data_ptr<int32_t>(),
            out_f32.data_ptr<float>(),
            block_threads,
            stream
        );
    }

    void v22_fused_obs_122(
        const at::Tensor& held_3,
        const at::Tensor& prev_act_6,
        const at::Tensor& airborne_ticks,
        const at::Tensor& prev_slip,
        const at::Tensor& lut_pos,
        const at::Tensor& lut_fwd,
        const at::Tensor& sec_offset,
        const at::Tensor& lookahead,
        const at::Tensor& ray_cos,
        const at::Tensor& ray_sin,
        const at::Tensor& ray_height,
        const at::Tensor& ray_range,
        const at::Tensor& out_obs,
        float drift_max_gauge,
        float inst_gauge_len,
        float inst_min_usable,
        float charger_dur,
        float lap_len,
        float total_race_len,
        float n_bins_f,
        int32_t n_bins_max,
        int32_t n_sections,
        const c10::optional<at::Tensor>& env_mask,
        int32_t block_threads
    ) const {
        c10::cuda::CUDAGuard guard(device_index_);
        const int32_t B = cfg_.envs;
        auto chk_f32 = [&](const at::Tensor& t, const char* name) {
            TORCH_CHECK(t.is_cuda() && t.get_device() == device_index_, name, " device mismatch");
            TORCH_CHECK(t.scalar_type() == at::kFloat && t.is_contiguous(), name, " must be contiguous float32");
        };
        auto chk_i32 = [&](const at::Tensor& t, const char* name) {
            TORCH_CHECK(t.is_cuda() && t.get_device() == device_index_, name, " device mismatch");
            TORCH_CHECK(t.scalar_type() == at::kInt && t.is_contiguous(), name, " must be contiguous int32");
        };
        chk_i32(held_3, "held_3");
        chk_f32(prev_act_6, "prev_act_6");
        chk_i32(airborne_ticks, "airborne_ticks");
        chk_f32(prev_slip, "prev_slip");
        chk_f32(lut_pos, "lut_pos");
        chk_f32(lut_fwd, "lut_fwd");
        chk_f32(sec_offset, "sec_offset");
        chk_f32(lookahead, "lookahead");
        chk_f32(ray_cos, "ray_cos");
        chk_f32(ray_sin, "ray_sin");
        chk_f32(ray_height, "ray_height");
        chk_f32(ray_range, "ray_range");
        chk_f32(out_obs, "out_obs");

        TORCH_CHECK(held_3.dim() == 2 && held_3.size(0) >= B && held_3.size(1) == 3, "held_3 must be (>=B, 3)");
        TORCH_CHECK(prev_act_6.dim() == 2 && prev_act_6.size(0) >= B && prev_act_6.size(1) == 6, "prev_act_6 must be (>=B, 6)");
        TORCH_CHECK(airborne_ticks.dim() == 1 && airborne_ticks.size(0) >= B, "airborne_ticks must be (>=B,)");
        TORCH_CHECK(prev_slip.dim() == 1 && prev_slip.size(0) >= B, "prev_slip must be (>=B,)");
        TORCH_CHECK(lut_pos.dim() == 2 && lut_pos.size(0) >= n_bins_max + 2 && lut_pos.size(1) == 3, "lut_pos shape invalid");
        TORCH_CHECK(lut_fwd.dim() == 2 && lut_fwd.size(0) >= n_bins_max + 2 && lut_fwd.size(1) == 3, "lut_fwd shape invalid");
        TORCH_CHECK(sec_offset.dim() == 1 && sec_offset.size(0) >= n_sections && n_sections >= 1, "sec_offset shape invalid");
        TORCH_CHECK(lookahead.dim() == 1 && lookahead.size(0) == 12, "lookahead must be (12,)");
        TORCH_CHECK(ray_cos.dim() == 1 && ray_cos.size(0) == 12, "ray_cos must be (12,)");
        TORCH_CHECK(ray_sin.dim() == 1 && ray_sin.size(0) == 12, "ray_sin must be (12,)");
        TORCH_CHECK(ray_height.dim() == 1 && ray_height.size(0) == 12, "ray_height must be (12,)");
        TORCH_CHECK(ray_range.dim() == 1 && ray_range.size(0) == 12, "ray_range must be (12,)");
        TORCH_CHECK(out_obs.dim() == 2 && out_obs.size(0) == B && out_obs.size(1) == 122, "out_obs must be (B, 122)");

        const int32_t* mask_ptr = nullptr;
        if (env_mask.has_value() && env_mask->defined()) {
            const at::Tensor& em = *env_mask;
            chk_i32(em, "env_mask");
            TORCH_CHECK(em.dim() == 1 && em.size(0) >= B, "env_mask must be (>=B,)");
            mask_ptr = em.data_ptr<int32_t>();
        }
        if (B <= 0) return;

        cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
        launch_v22_fused_obs_122(
            scene_, cfg_, env_,
            held_3.data_ptr<int32_t>(),
            prev_act_6.data_ptr<float>(),
            airborne_ticks.data_ptr<int32_t>(),
            prev_slip.data_ptr<float>(),
            lut_pos.data_ptr<float>(),
            lut_fwd.data_ptr<float>(),
            sec_offset.data_ptr<float>(),
            lookahead.data_ptr<float>(),
            ray_cos.data_ptr<float>(),
            ray_sin.data_ptr<float>(),
            ray_height.data_ptr<float>(),
            ray_range.data_ptr<float>(),
            mask_ptr,
            out_obs.data_ptr<float>(),
            drift_max_gauge,
            inst_gauge_len,
            inst_min_usable,
            charger_dur,
            lap_len,
            total_race_len,
            n_bins_f,
            n_bins_max,
            n_sections,
            B,
            block_threads,
            stream
        );
    }

    int device_index() const { return device_index_; }
    const SceneView& scene() const { return scene_; }
    const RouteView& route() const { return route_; }
    const SimConfig& cfg() const { return cfg_; }
    const EnvView& env() const { return env_; }

private:
    int device_index_ = 0;
    SceneView scene_{};
    RouteView route_{};
    SimConfig cfg_{};
    EnvView env_{};
    std::vector<at::Tensor> pinned_tensors_;
};

using KartSearchOrchestrator = KartSearchOrchestratorT<KartCudaContext>;

}  // namespace kart_cuda

PYBIND11_MODULE(TORCH_EXTENSION_NAME, m) {
    m.doc() = "KartSim V20.0 Native CUDA C++ Register-Resident Megakernel Extension (0-ULP)";
    py::class_<kart_cuda::KartCudaContext>(m, "KartCudaContext")
        .def(py::init<const py::dict&, const py::dict&, const py::dict&, const py::dict&>(),
             py::arg("scene"), py::arg("route"), py::arg("cfg"), py::arg("env"))
        .def("bind_all", &kart_cuda::KartCudaContext::bind_all,
             py::arg("scene"), py::arg("route"), py::arg("cfg"), py::arg("env"))
        .def("step_ordered_events", &kart_cuda::KartCudaContext::step_ordered_events,
             py::arg("events"), py::arg("lengths"), py::arg("active_mask") = py::none(),
             py::arg("run_fast_tail") = true, py::arg("block_threads") = 64)
        .def("step_want_keys", &kart_cuda::KartCudaContext::step_want_keys,
             py::arg("want_keys"),
             py::arg("active_mask") = py::none(),
             py::arg("run_fast_tail") = true,
             py::arg("block_threads") = 64)
        .def("rollout_want_keys_k", &kart_cuda::KartCudaContext::rollout_want_keys_k,
             py::arg("wk_seq_k"),
             py::arg("k_total"),
             py::arg("step_start"),
             py::arg("step_count"),
             py::arg("base_tick"),
             py::arg("active_mask") = py::none(),
             py::arg("init_accum") = true,
             py::arg("do_accum") = true,
             py::arg("deactivate_done") = false,
             py::arg("run_fast_tail") = true,
             py::arg("block_threads") = 64)
        .def("rollout_macro_k", &kart_cuda::KartCudaContext::rollout_macro_k,
             py::arg("macro_cfg"),
             py::arg("k_total"),
             py::arg("step_start"),
             py::arg("step_count"),
             py::arg("base_tick"),
             py::arg("base_seg_step"),
             py::arg("has_seed"),
             py::arg("fin_prog"),
             py::arg("seed_wk_k") = py::none(),
             py::arg("seed_shift") = py::none(),
             py::arg("record_wk_out") = py::none(),
             py::arg("record_wk") = false,
             py::arg("active_mask") = py::none(),
             py::arg("init_accum") = true,
             py::arg("do_accum") = true,
             py::arg("deactivate_done") = true,
             py::arg("run_fast_tail") = true,
             py::arg("block_threads") = 64)
        .def("post_tick_accum", &kart_cuda::KartCudaContext::post_tick_accum,
             py::arg("tail_buf"),
             py::arg("base_tick"),
             py::arg("step_i"),
             py::arg("solver_fast"),
             py::arg("deactivate_done"),
             py::arg("block_threads") = 128)
        .def("query_v22_rays_fp32", &kart_cuda::KartCudaContext::query_v22_rays_fp32,
             py::arg("origins"),
             py::arg("dirs"),
             py::arg("ranges"),
             py::arg("out_frac"),
             py::arg("block_threads") = 128,
             py::arg("env_mask") = py::none())
        .def("step_v22_1x8ms", &kart_cuda::KartCudaContext::step_v22_1x8ms,
             py::arg("wk0"),
             py::arg("out_i32"),
             py::arg("out_f32"),
             py::arg("active_mask") = py::none(),
             py::arg("heavy_wall_slam_kmh") = 25.0f,
             py::arg("block_threads") = 64)
        .def("step_v22_2x8ms", &kart_cuda::KartCudaContext::step_v22_2x8ms,
             py::arg("wk0"),
             py::arg("wk1"),
             py::arg("out_i32"),
             py::arg("out_f32"),
             py::arg("active_mask") = py::none(),
             py::arg("heavy_wall_slam_kmh") = 25.0f,
             py::arg("block_threads") = 64)
        .def("v22_fused_obs_122", &kart_cuda::KartCudaContext::v22_fused_obs_122,
             py::arg("held_3"),
             py::arg("prev_act_6"),
             py::arg("airborne_ticks"),
             py::arg("prev_slip"),
             py::arg("lut_pos"),
             py::arg("lut_fwd"),
             py::arg("sec_offset"),
             py::arg("lookahead"),
             py::arg("ray_cos"),
             py::arg("ray_sin"),
             py::arg("ray_height"),
             py::arg("ray_range"),
             py::arg("out_obs"),
             py::arg("drift_max_gauge"),
             py::arg("inst_gauge_len"),
             py::arg("inst_min_usable"),
             py::arg("charger_dur"),
             py::arg("lap_len"),
             py::arg("total_race_len"),
             py::arg("n_bins_f"),
             py::arg("n_bins_max"),
             py::arg("n_sections"),
             py::arg("env_mask") = py::none(),
             py::arg("block_threads") = 128);

    py::class_<kart_cuda::KartSnapshotBank, std::shared_ptr<kart_cuda::KartSnapshotBank>>(m, "KartSnapshotBank")
        .def(py::init<
                 const std::vector<at::Tensor>&,
                 int32_t,
                 const c10::optional<at::Tensor>&,
                 const c10::optional<at::Tensor>&>(),
             py::arg("row_major_tensors"),
             py::arg("envs"),
             py::arg("n_pack") = py::none(),
             py::arg("f_pack") = py::none())
        .def("rebind", &kart_cuda::KartSnapshotBank::rebind,
             py::arg("row_major_tensors"),
             py::arg("envs"),
             py::arg("n_pack") = py::none(),
             py::arg("f_pack") = py::none())
        .def_property_readonly("num_envs", &kart_cuda::KartSnapshotBank::num_envs)
        .def_property_readonly("row_u32", &kart_cuda::KartSnapshotBank::row_u32)
        .def_property_readonly("num_tensors", &kart_cuda::KartSnapshotBank::num_tensors)
        .def_property_readonly("device_index", &kart_cuda::KartSnapshotBank::device_index)
        .def("alloc_bank", &kart_cuda::KartSnapshotBank::alloc_bank,
             py::arg("capacity"))
        .def("save", &kart_cuda::KartSnapshotBank::save,
             py::arg("bank") = py::none(),
             py::arg("env_indices") = py::none(),
             py::arg("bank_indices") = py::none())
        .def("capture", &kart_cuda::KartSnapshotBank::save,
             py::arg("bank") = py::none(),
             py::arg("env_indices") = py::none(),
             py::arg("bank_indices") = py::none())
        .def("restore", &kart_cuda::KartSnapshotBank::restore,
             py::arg("bank"),
             py::arg("src_indices") = py::none(),
             py::arg("dst_indices") = py::none())
        .def("gather", &kart_cuda::KartSnapshotBank::gather,
             py::arg("src_bank"),
             py::arg("src_indices"),
             py::arg("dst_bank") = py::none())
        .def("scatter", &kart_cuda::KartSnapshotBank::scatter,
             py::arg("src_bank"),
             py::arg("dst_bank"),
             py::arg("src_indices") = py::none(),
             py::arg("dst_indices") = py::none())
        .def("clone_slots", &kart_cuda::KartSnapshotBank::clone_slots,
             py::arg("bank"),
             py::arg("src_indices"),
             py::arg("dst_indices"));

    py::class_<kart_cuda::KartSearchOrchestrator, std::shared_ptr<kart_cuda::KartSearchOrchestrator>>(
        m, "KartSearchOrchestrator"
    )
        .def(py::init<
                 kart_cuda::KartCudaContext*,
                 const py::dict&,
                 std::shared_ptr<kart_cuda::KartSnapshotBank>>(),
             py::arg("ctx"),
             py::arg("env"),
             py::arg("snap_bank") = nullptr,
             py::keep_alive<1, 2>())
        .def("rebind", &kart_cuda::KartSearchOrchestrator::rebind,
             py::arg("ctx"),
             py::arg("env"),
             py::arg("snap_bank") = nullptr,
             py::keep_alive<1, 2>())
        .def("rollout_want_keys_batch", &kart_cuda::KartSearchOrchestrator::rollout_want_keys_batch,
             py::arg("wk_seq"),
             py::arg("time_major") = true,
             py::arg("active_mask") = py::none(),
             py::arg("restore_bank") = py::none(),
             py::arg("parent_indices") = py::none(),
             py::arg("capture_out_bank") = py::none(),
             py::arg("capture_bank_indices") = py::none(),
             py::arg("base_tick") = 0,
             py::arg("finish_line_prog") = 0.0f,
             py::arg("heavy_wall_slam_kmh") = 25.0f,
             py::arg("max_wall_hits") = -1,
             py::arg("max_rescues") = -1,
             py::arg("max_airborne_starts") = -1,
             py::arg("deactivate_done") = true,
             py::arg("deactivate_on_fail") = true,
             py::arg("early_stop") = true,
             py::arg("audit_airborne") = true,
             py::arg("run_fast_tail") = true,
             py::arg("chunk_k") = 40,
             py::arg("use_cuda_graph") = true,
             py::arg("block_threads") = 64,
             py::arg("clone_outputs") = false,
             py::arg("early_stop_check_interval") = 1)
        .def("rollout_macro_batch", &kart_cuda::KartSearchOrchestrator::rollout_macro_batch,
             py::arg("macro_cfg"),
             py::arg("segment_ticks"),
             py::arg("active_mask") = py::none(),
             py::arg("restore_bank") = py::none(),
             py::arg("parent_indices") = py::none(),
             py::arg("capture_stage_bank") = py::none(),
             py::arg("capture_out_bank") = py::none(),
             py::arg("seed_wk_k") = py::none(),
             py::arg("seed_shift") = py::none(),
             py::arg("record_wk") = false,
             py::arg("reset_rdown_state") = false,
             py::arg("base_tick") = 0,
             py::arg("base_seg_step") = 0,
             py::arg("finish_line_prog") = 0.0f,
             py::arg("heavy_wall_slam_kmh") = 25.0f,
             py::arg("max_wall_hits") = -1,
             py::arg("max_rescues") = -1,
             py::arg("deactivate_done") = true,
             py::arg("deactivate_on_fail") = true,
             py::arg("early_stop") = true,
             py::arg("run_fast_tail") = true,
             py::arg("block_threads") = 64,
             py::arg("clone_outputs") = false,
             py::arg("early_stop_check_interval") = 1)
        .def("reset_graphs", &kart_cuda::KartSearchOrchestrator::reset_graphs)
        .def_property_readonly("graph_cache_size", &kart_cuda::KartSearchOrchestrator::graph_cache_size)
        .def_static("has_fused_cuda_kernels", &kart_cuda::KartSearchOrchestrator::has_fused_cuda_kernels);
}
