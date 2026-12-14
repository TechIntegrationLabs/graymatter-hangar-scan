# System write-up

## Why this fleet

A ground-truth point counts as covered only if an output point lies within 3 mm of it. That makes the position error of each single point the thing to design around, more than range or point count. We listed ten ways to carry and locate the scanners, built the ones our simulator could run, and measured them on the same three objects with the same code. The other options have an error-budget estimate and a reason. All ten, with a diagram each, are on the Design tab of the viewer and in `docs/rationale/README.md`.

{{rationale_table}}

- Scanner pose from wheel odometry and crane encoders alone does not survive the 3 mm rule. The odometry row is the same fleet with the survey spheres switched off.
- Fixed scanners on the catwalks are 45 to 60 m from an object on the floor. At that range nearly every point is outside the accuracy the export accepts, so a fixed network measures almost nothing within 3 mm.
- Rovers alone match the full fleet on a low object and fall well behind on a tall one, because a mast on the floor sees upper surfaces only at a grazing angle. The hangar crane is already there, so the overhead view costs scanners and a retrofit, not a new machine.
- The crane and catwalk scanners without rovers lose the sides near the floor and every underside.
- One, two and three scanners under the hook give the same coverage on the mid-size objects, and two is as fast as three there. {{crane_count_note}}

## Architecture

The idea is to track the sensor, not the robot. {{n_spheres}} passive survey spheres (145 mm) are mounted on wall standoffs at four heights and surveyed once. Every scan station finds its own pose by resecting on those spheres with the scanner itself, so robot odometry never positions a point. The fleet is {{rovers}} AgileX Ranger Mini 3.0 rovers, each carrying one Leica RTC500 terrestrial laser scanner, plus {{crane_scanners}} Leica RTC700 scanners hung inverted on a short spreader beam under the hook block of the hangar's existing overhead crane, 0.6 m apart. The rovers alternate between two scanner mounts: a 1.6 m mast, and a low riser that puts the optical centre at 0.65 m so the rover can drive under a raised object and look up. That is {{sensor_count}} perception sensors against the limit of 20. The spheres are passive and are not counted.

The software is split in two processes that only talk through frozen message contracts. The simulator owns the ground truth: it ray-casts the scanners against the object and the hangar, adds noise, and returns measurement packets. The controller sees only those packets, the public hangar model and its own estimates. A field denylist in the codec and an import boundary check keep poses, normals, face ids and coverage on the simulator side.

## Scan strategy

Nothing about the object is given to the controller. It first scans the empty floor coarsely from a few stations and differences those scans against the known hangar model. Returns that sit in front of the expected hangar surface and persist across views form the region of interest.

Detail scanning is next-best-view planning on a surfel model built only from the system's own measurements. Each 15 cm patch holds a bitmap of 2.5 mm cells, and a cell is good when a point of acceptable predicted accuracy has landed in it. Candidate stations are ray-cast against the model, ranked by new good cells per unit of time including travel, and chosen by lazy greedy selection with a 2-opt route. Paths run only through floor the system has itself observed to be free, so unobserved floor is never treated as safe.

A model built only from measurements cannot ask for surface it has never seen, so two walks come before the gain-driven planning. Rovers first stand at intervals around the object's footprint. The rovers with the low scanner mount then drive under every raised part they fit beneath and look up from stations at most 3.5 m apart. In an earlier 787 run without the second walk, the fuselage underside between the nose gear and the wing was 70 to 100 percent unmeasured, because a belly 2 m above the floor is only seen at a grazing angle from beside it.

Rovers never scan while moving. Each station is one azimuth sweep, split into runs of constant angular step, so every direction is visited once at the step its surfaces need. The rovers and the crane run on a shared mission clock: the unit with the lowest clock moves next, so nobody plans with information a teammate has not yet measured.

## Position estimation

At each station the scanner is pointed at up to 96 survey spheres, chosen so that they surround the instrument, span the four mounting heights, and are not hidden behind what has already been measured. Each sphere centre is fitted from its returns. The pose comes from a weighted Kabsch fit followed by Gauss-Newton on SE(3) with Huber weights, chi-square outlier rejection, a target-spread gate that refuses poor geometry, and a 6 by 6 covariance. A seventh parameter estimates the scanner's range addition constant for that setup, using the datasheet value of 1.2 mm plus 10 ppm as a prior, and removes it from that setup's ranges. The constant is logged per packet, and the provenance audit applies exactly that logged value. Next to a large object the visible spheres sit mostly on one side, which makes the constant hard to separate from position, so spheres seen over or under the object on the far side are always included. Robot odometry is never an input to a point position.

## Registration and merge

There is no cloud-to-cloud registration step that can fail. Every station is already in the surveyed hangar frame by construction, so scans from different rovers and from the crane line up as far as the resection and survey allow. The merge is a filter followed by selection. The filter removes mixed pixels, points with a large predicted sigma, grazing incidence, points outside the region of interest, and points too close to a hangar surface. Clusters of points that run along the building, such as returns around catwalk rails, are also left out: a connected cluster is dropped when most of its points lie within 0.25 m of the hangar model and above the floor. Selection keeps the best real measurement in each 1.5 mm cell, then thins to a 2.6 mm minimum spacing in best-first order, so every dropped point has a kept point within 2.6 mm and the density is even. There is no meshing, no averaging and no synthetic point.

## Hardware reasoning

Terrestrial laser scanners were chosen because the 3 mm criterion is hard for anything else. A scanner at a standoff of 2 to 7 m has sub-millimetre range noise, and the RTC series can detect and measure targets to 75 m, which is what the resection needs. Putting them on cheap rovers keeps the platform cost small next to the scanner cost. The crane carries {{crane_scanners}} more scanners over the top of the object, where a rover mast sees only grazing angles. Hanging them side by side lets one crane stop serve several scan windows at once, and in the 787 runs the crane with a single scanner set the length of the mission. The crane is existing infrastructure; only an automation and anti-sway retrofit is priced.

Passive spheres were chosen over active beacons or a tracker because they cost little, need no power, and do not use a sensor slot. A one-time tracker survey sets their positions.

Rejected options:
- Drones. None publishes millimetre-class global accuracy over a whole structure, and downwash near a light object is a risk.
- SLAM-only localisation. It drifts at the scale of centimetres over a hangar, which is larger than the whole 3 mm budget.
- Fixed scanner networks at long standoff. At 25 to 40 m the finest practical pitch and beam size are several millimetres, so a fixed network cannot reach 3 mm on surfaces that far away.

## Realism choices

Random noise terms are the datasheet values multiplied by 1.5, rather than best case, and scale with range and with the reciprocal of the cosine of the incidence angle. Each setup draws its own range offset from the datasheet 1.2 mm plus 10 ppm. Mixed pixels are modelled at edges, validity tapers to zero between 70 and 85 degrees of incidence, and each station pays a settle time for levelling and a longer one on the crane for sway. Scan time is charged as head rotation: the datasheet full dome (100 s at 6 mm at 10 m) is half a turn of the head, because each mirror turn measures the column ahead and the column behind. A window on one side of the scanner therefore costs twice as much per column as a full circle, a window and the one opposite it at the same step share their rotation, and the 2 MHz pulse rate slows the mirror at the finest step. Rover pose noise and crane encoder noise follow the organisers' published sample values, so scores are comparable. Battery runtime and charge time are modelled, and a rover returns to its dock at 15 percent charge. The simulator checks the rover body, mast and scanner against the object, the hangar and the other robots, and every collision is logged with time and parts and shown in the viewer. The planned contact with the object is none.

## Compliance

The controller reads only the public hangar model, measurement packets and its own configuration. The import boundary is enforced by import-linter and by a token scan in the test suite, and the codec refuses fields that would carry ground truth. Every output point traces to a signed packet: packets carry an HMAC and are hash-chained, and an independent audit recomputes every output row from the packets and the logged poses. The audit result is part of the measured results.

## Measured results

{{results_table}}

{{results_notes}}

## Next phase

- A mirror cart for the lowest undersides. A flat first-surface mirror on a 10 cm cart, with survey spheres at its corners, lets a rover scanner measure a floor pan that no rover fits under. The audit would need to understand reflected points, so it was left out of this build.
- A second pair of low rovers for aircraft. In the 787 run the two mast rovers ran out of useful work well before the end, and the two low rovers finished the underside alone.

## Limits and caveats

- Undersides of objects that rest on the floor cannot be seen by any sensor. Coverage over the observable surface is reported next to total coverage so this limit is visible.
- No scanner in the fleet fits under a surface lower than about 0.6 m. The floor pan of a vehicle or the base of a machine on feet is therefore missed even though a line of sight exists. The results notes give, per object, the share of surface that no scanner reached. The mirror cart under Next phase is aimed at exactly this.
- Crane speeds, accelerations and the anti-sway behaviour are assumptions, not manufacturer figures. Rover accelerations and some charge times are also assumptions.
- The Leica scanner mesh in the viewer is a model built from datasheet dimensions, because Leica publishes no public CAD. It is flagged as a proxy. The Ranger Mini mesh comes from the manufacturer's simulation package, whose licence field is not filled in.
- The RTC500 and RTC700 prices are not published, and several structure, network and service prices are estimates. Each is labelled in the table.
- Scan times for partial windows are derived from the datasheet full-dome time and the mirror geometry. Leica does not publish window scan times for the RTC series.
- The scanners under the crane hook hang 0.6 m apart. Their bodies are not modelled as obstacles to each other's rays. A neighbour sits within about 11 degrees of the horizontal, and the crane only scans surfaces well below that.
- The 0.5 mm sphere survey accuracy is assumed. A weaker survey would add directly to the position error.
- The mission stops at a cap of two hours of simulated time if the planner has not finished by then. The 787 run ends at that cap with coverage still rising slowly; the coverage against time figures are listed under the results table.
- Cost and time, stated plainly. This fleet costs more than the organisers' sample system and more than the average the organisers publish for judged entries, and the 787 mission runs to the two-hour cap (122.4 min simulated in run b787_final). Both are weaknesses against the time and cost criteria and we do not hide them.
- Why it looks this way. I leaned into the creative side of the brief: start from the hardest requirement, 3 mm over a whole aircraft, find a system that meets it, then work backwards to something cheaper. I like to think big first and trim after. On a real job I would be more practical: size the fleet to the object and the tolerance the customer needs, start from the rovers-only or two-scanner crane variants measured above, and add scanners only where a measured gap justifies the money.
- The hardware total is above the organisers' sample system. The scanners are most of it, as the BOM lines show, and the write-up above names the first reduction we would test.
- The run time shown is simulated mission time. The wall-clock figure is the time this simulation needed on one workstation.
