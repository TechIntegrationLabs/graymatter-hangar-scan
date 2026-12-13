"""Rule 7/8: nothing that looks like ground truth may be a controller-facing field."""
from contracts.messages import FORBIDDEN_FIELD_PATTERN, controller_facing_field_names


def test_no_ground_truth_field_names():
    bad = [(t, f) for t, f in controller_facing_field_names() if FORBIDDEN_FIELD_PATTERN.search(f)]
    assert not bad, bad


def test_pattern_catches_examples():
    for name in ["gt_pose", "true_position", "object_pose", "vertices", "face_id", "normals", "coverage_pct"]:
        assert FORBIDDEN_FIELD_PATTERN.search(name)
