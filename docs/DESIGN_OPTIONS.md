# Design options

The ten options that were considered are in `docs/rationale/README.md` and on the Design tab of
the viewer. Each has a diagram, a measured result or an error-budget estimate, and the reason it
was or was not chosen. That document is generated from stored runs
(`python -m tools.rationale.build`), so it is the one to trust. This page only records how the
list changed while the system was built.

## What changed between the first list and the final fleet

- **The crane went from one scanner to a cluster.** The first plan hung a single scanner under
  the hook. In the early 787 runs the crane was still working long after the rovers had finished,
  so the scanners now hang side by side on a short beam and one crane stop serves several scan
  windows. On mid-size objects one, two and three scanners measure the same coverage, and the
  third is kept for aircraft-size objects only. See the crane rows in the rationale table.
- **Every other rover got a low mount.** A mast at 1.6 m sees almost nothing of the underside of
  a raised object. Half the rovers now carry the scanner at 0.65 m and drive under anything they
  fit beneath.
- **Fixed scanners on the catwalks were built, measured and dropped.** They were an approved
  upgrade in the first list. At 45 to 60 m from the object nearly every point falls outside the
  accuracy the export accepts. The simulator still supports them (`--catwalk N`) so the
  comparison can be repeated.
- **The tracker and the arm-mounted camera were not built.** A laser tracker that follows a
  close-range camera on an arm would reach gear bays and other recesses. It adds a second
  localisation chain and a manipulator to simulate honestly, and the time went to making the
  scanner fleet finish its mission instead. It stays in the rationale as an estimate.
- **Odometry-only positioning was added as a control.** It is the same fleet with the survey
  spheres switched off, to show what the sphere network buys.

## Not simulated, and why

Mirror carts, a profiler swept by the crane bridge, laser radar anchor patches, a cable robot and
a crawler that drives on the object are described in the rationale with an estimate each. None of
them is in the simulator, so none of them has a measured number, and none is claimed.
