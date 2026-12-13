# C1: collision demonstration

The rule: robots must never touch the object, and every collision (object, hangar, other robot)
must be detected, shown in the viewer and logged with time and parts. Normal runs have zero
collisions, so this adds a deliberate failure scenario.

## Files

- `tools/collision_demo/main.py`: stand-in controller (imports only `contracts` and `common`).
- `tests/unit/test_collision_demo.py`: the same three situations in process.
- `web/scripts/shot-collision.mjs`: viewer screenshots.

## Commands

Unit test (about 5 s):

    PYTHONPATH=. python -m pytest -q tests/unit/test_collision_demo.py -p no:warnings

Real run. The runner cannot pass extra arguments to a controller module, so the object
position goes in an environment variable (the `--object-xy X Y` option does the same by hand).
`objects/box.stl` has bounds x 5.4..6.6, y -4.4..-3.6, z 0..0.6, so the centre is (6.0, -4.0).

    export HANGAR_RUNS_DIR=L:/Projects/graymatter-runs
    export COLLISION_DEMO_OBJECT_XY=6.0,-4.0
    PYTHONPATH=. python -m runner.scan L:/Projects/graymatter-runs/objects/box.stl \
      --out collision_demo_v2 --seed 1 --rovers 2 --crane 0 --no-eval \
      --ctrl-module tools.collision_demo.main

(The first attempt, `collision_demo`, had no retreat move and logged rover_0 touching the object
a second time in scenario c; `collision_demo_v2` is the one documented here.)

Move sequence and simulator answers (from the controller console):

    [a-object] rover_0 -> (6.0, -4.0): ok=False t=33.81s safety=bump msg='stopped on contact'
    [b-wall]   rover_1 -> (45.0, -30.0): ok=False t=3.93s safety=bump msg='stopped on contact'
    [retreat]  rover_0 -> (-20.0, -30.0): ok=True  (no collision; backs rover_0 off the object)
    [c-rover]  rover_0 -> (39.6, -30.0): ok=False t=101.62s safety=bump msg='stopped on contact'

The simulator does not refuse any command: it simulates the drive and stops the robot on contact.

## `sim/collisions.jsonl` (L:/Projects/graymatter-runs/collision_demo_v2/sim/collisions.jsonl)

    {"t":33.81,"unit":"rover_0","part":"rover_0/base","other":"object","position":[5.400,-4.399,0.315],"penetration":0.0007,...}
    {"t":3.93,"unit":"rover_1","part":"rover_1/base","other":"hangar","position":[40.000,-30.266,0.429],"penetration":0.0006,...}
    {"t":101.62,"unit":"rover_0","part":"rover_0/base","other":"rover_1","position":[39.309,-29.727,0.455],"penetration":0.0014,...}

`report.json` has `collisions.count = 3` (with the items). `replay.json` has a `collisions` list
with the same three records (`t`, `unit`, `a` = part, `b` = other, `xyz`, `penetration_m`).
The audit passes with an empty cloud (no scan was taken).

Note: `t` is the unit's own clock, so the rover_1 wall contact (3.9 s) comes earlier than rover_0's
object contact (33.8 s) although it was commanded later.

## Viewer evidence

Served with a static server over a copy of `web/dist` plus the run's `replay.json` and
`report.json`, then `node web/scripts/shot-collision.mjs <base> <base>/run/ <prefix> 35,end`.

- `docs/agents/c1_marker-mobile-35.png`: 375x812 at 00:00:35, details sheet closed. Red collision marker at the object contact point.
- `docs/agents/c1_shot-desktop-35.png`: 1440x900 at 00:00:35. Marker visible in the scene; the side panel lists "COLLISIONS (3)" with time and parts, e.g. `00:00:34 rover_0/base and object, rover_0/base touched object at 5.4, -4.4, 0.3 m`. The summary row "Collisions" reads 3 (red).
- `docs/agents/c1_shot-mobile-35.png`: 375x812 with the Run Details sheet open, showing the same three list entries (the sheet covers the 3D view).
- `docs/agents/c1_shot-desktop-end.png`, `c1_shot-mobile-end.png`: end of the run.

The only console error is a 404 for `controller/object_preview.ply` (the demo has no cloud; the
copy served did not include it).

## What the system does not do

- Contact is recorded with the part on the robot (`rover_0/base`) and the other body by name
  (`object`, `hangar`, `rover_1`); the part of the hangar or the object that was touched is not named, only its position.
- The reported contact is the deepest one at the moment of stopping; `all` lists every part pair in contact.
- The viewer's collision marker is at the contact point and shows from the collision time on;
  it is small relative to the hangar at the default camera, and the "Collision at ..." popup
  only appears after selecting an entry.
- Starting a move while still touching something logs a new collision immediately (seen in the
  first attempt), so a controller must back away before any other move.
