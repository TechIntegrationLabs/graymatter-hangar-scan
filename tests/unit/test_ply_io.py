import numpy as np

from common.ply_io import HEADER_BYTES, PlyReader, PlyWriter, read_xyz, write_ply


def test_roundtrip_chunked(tmp_path):
    rng = np.random.default_rng(0)
    xyz = rng.uniform(-40, 40, (25_001, 3)).astype(np.float32)
    sid = rng.integers(0, 20, 25_001).astype(np.uint8)
    p = tmp_path / "a.ply"
    with PlyWriter(p) as w:
        for a in range(0, len(xyz), 7000):
            w.write(xyz[a : a + 7000], sid[a : a + 7000])
    assert p.stat().st_size == HEADER_BYTES + 13 * len(xyz)
    r = PlyReader(p)
    assert len(r) == len(xyz)
    assert np.array_equal(r.xyz(), xyz)
    assert np.array_equal(r.sensor_id(), sid)
    got = np.concatenate([c for _, c in r.iter_xyz(10_000)])
    assert np.array_equal(got, xyz)
    assert np.array_equal(r.xyz(5, 9), xyz[5:9])


def test_empty_and_header_text(tmp_path):
    p = tmp_path / "e.ply"
    with PlyWriter(p):
        pass
    assert len(PlyReader(p)) == 0
    assert read_xyz(p).shape == (0, 3)
    head = open(p, "rb").read(HEADER_BYTES).decode()
    assert head.startswith("ply\nformat binary_little_endian 1.0\n") and head.endswith("end_header\n")


def test_open3d_and_plyfile_can_read(tmp_path):
    xyz = np.random.default_rng(1).uniform(0, 1, (1000, 3)).astype(np.float32)
    p = tmp_path / "o.ply"
    write_ply(p, xyz, 3)
    import open3d as o3d

    pc = o3d.io.read_point_cloud(str(p))
    assert len(pc.points) == 1000
    assert np.allclose(np.asarray(pc.points), xyz, atol=1e-6)
    from plyfile import PlyData

    v = PlyData.read(str(p))["vertex"]
    assert len(v) == 1000 and int(v["sensor_id"][0]) == 3


def test_reads_foreign_double_ply(tmp_path):
    p = tmp_path / "d.ply"
    pts = np.array([[1, 2, 3], [4, 5, 6]], dtype="<f8")
    with open(p, "wb") as f:
        f.write(
            b"ply\nformat binary_little_endian 1.0\nelement vertex 2\nproperty double x\nproperty double y\n"
            b"property double z\nend_header\n"
        )
        f.write(pts.tobytes())
    assert np.allclose(read_xyz(p), pts)
