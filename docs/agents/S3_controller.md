# S3: controller perception + fusion

Modules (all under `controller/`, imports only contracts, common, numpy/scipy/open3d/yaml):

| Module | API |
|---|---|
| `localization/station.py` | `load_survey()`, `localize_station(TargetScan, survey) -> StationPose{T_world_sensor, cov6, ok, used, rms, sigma_pos, sigma_rot}`, `sensor_to_world(T, xyz)` (float64 math, float32 out). `ok=False` means the station is unusable; there is no odometry fallback. |
| `discovery/foreground.py` | `extract_foreground(batch, station, hangar, target_xyz, margin_m) -> ForegroundResult{fg_mask, floor_mask, fg_points, floor_points, world, .points}` |
| `discovery/roi.py` | `RoiAccumulator.from_config(mission_cfg)`, `.add(station_id, *point_sets)`, `.compute() -> RoiResult{ok, aabb_min, aabb_max, points, centre, footprint}` |
| `fusion/store.py` | `RawPointStore(out_dir, spill_points=2e7).add(batch, station, sensor_index) -> packet_id`; `get`, `iter_packets`, `iter_world_chunks`, `pose`, `sensor_index`. Per-point predicted sigma as specified. Spills whole packets to `out_dir/_spool/*.npz`. |
| `fusion/export.py` | `export(store, out_dir, cfg, hangar=None, roi=None) -> stats`. cfg may be the whole mission.yaml dict or its `export` block. |
| `fusion/ply_writer.py` | `PlyStreamWriter`, `write_ply`, `read_ply`, `read_rows` (private, 256-byte fixed header rewritten on close). |
| `stations.py` | `candidate_stations(roi_min, roi_max, object_points, hangar, standoffs, clearance_m)`, `Station{x,y,yaw,T_world_sensor}`, `estimate_scan_windows(station, roi_points, target_spacing_m, hangar=None)` |

## Export outputs (out_dir)
`object.ply`, `object_preview.ply`, `provenance.npz` (`packet_id` int64, `index` int32, one per PLY row),
`poses.json` ({packet_id: 4x4}, contributing packets only), `poses_meta.json` (sensor index + cov6), `export_stats.json`.
Row i == float32(T[pid] @ xyz[pid][idx] in float64): same formula as `Packet.world` / `sensor_to_world`.

## Export pipeline and memory
Per packet: drop mixed / sigma / incidence (PCA normals, 16 NN, 5 mm voxel copy, packets above 2e7 pts are
processed in azimuth slabs) / hangar proximity -> survivors are bucketed into voxel-aligned 3 m shards on disk
-> per shard: keep-best (lowest sigma per 1.5 mm cell, ties by packet,index) then exact greedy spacing
(Luby-style rounds on cKDTree pairs) with a halo of finalised neighbour-shard border points -> streamed to PLY.
Peak RAM is about one packet plus one shard. Measured ~17 s per 6e6 input points.

## Decisions the integrator should know
- `floor_exception_min_z_m` (default 2.5 mm): the "objects touch the floor" exception inside the ROI footprint only
  applies to points at z >= 2.5 mm, otherwise the whole floor under the ROI would be exported as object. Set 0 to be literal.
- Floor-object candidates must have hangar distance >= 0.5 * height, so wall/column bases are not mistaken for plates.
- ROI keeps a cluster if seen from >= persistence_views stations or has >= 500 raw points from one station.
  ROI z is clipped to [0, eaves]; xy to the floor area.
- `estimate_scan_windows` pads 4 mrad, splits at +-pi, chooses step = clip(target_spacing / farthest range, 0.0003, 0.002).
- Candidate stations sample hangar clearance at heights 1.0/1.6/2.0 m (the floor itself is at distance = height) and the
  object cloud at 0.1/0.5/1.0/1.6 m; required clearance = clearance_m + 0.44 (rover half diagonal).
- The store never accepts a batch from a station with `ok=False`.
