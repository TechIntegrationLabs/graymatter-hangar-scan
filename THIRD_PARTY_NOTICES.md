# Third-party notices

| Component | Use | License / status |
|---|---|---|
| AgileX Ranger Mini v3 URDF + meshes (github.com/agilexrobotics/ugv_gazebo_sim, `ranger_mini/ranger_mini_v3`) | Product model in the viewer (rule 16); meshes decimated, joint layout unchanged | Manufacturer-published; package.xml license field is "TODO" (none declared). Used for visualisation of the purchased product only. |
| Leica RTC500/RTC700 model (`assets/leica_rtc`) | Product model in the viewer | Our own datasheet-dimension model (no public vendor CAD). Marked `proxy: true`. |
| Hangar STL (`public/hangar.stl`) | Map | Provided by the challenge organizers (GrayMatter Robotics). |
| NumPy, SciPy (BSD-3), Open3D (MIT), trimesh (MIT), python-fcl (BSD), Numba (BSD-2), Rtree (MIT), pyzmq (BSD/LGPL-with-exception), msgpack (Apache-2.0), PyYAML (MIT), FastAPI (MIT), Uvicorn (BSD), python-multipart (Apache-2.0), ReportLab (BSD) | Runtime libraries (`requirements.txt`) | as stated |
| manifold3d (Apache-2.0) | Boolean operations in the benchmark object generator only | as stated |
| pytest (MIT), Hypothesis (MPL-2.0), import-linter (BSD), Ruff (MIT), HTTPX (BSD), plyfile (GPL-3.0-or-later) | Tests and checks only (`requirements-dev.txt`); plyfile is an independent PLY reader used by one test to cross-check our writer and is not shipped or imported by the pipeline | as stated |
| three.js (MIT), React (MIT), @react-three/fiber + drei (MIT), Zustand (MIT), Vite (MIT) | Web viewer | as stated |
| cloudflared (Apache-2.0) | Tunnel for the hosted demo backend; not part of the repository | as stated |

No code from other challenge participants was viewed or used.
