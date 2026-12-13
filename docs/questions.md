# Questions for the organisers (drafts for Will to post, or not)

None of these block the submission. Each has a stated assumption in the repo, so the entry is
complete whichever way the answer goes.

1. **Crane motion limits.** The hangar model shows the overhead crane parked with its hook block at
   about x = -12 m, y = 6 m, hook underside z = 19.5 m. Are bridge, trolley and hoist speeds and
   accelerations published anywhere? We assumed conservative values for a double-girder crane of
   this span and labelled them as assumptions in `config/platforms.yaml`. We also keep the hung
   scanner between z = 6 m and 18.6 m.

2. **Reference targets on the hangar structure.** We mount 199 passive survey spheres on wall
   standoffs at four heights and survey them once with a laser tracker (listed and priced in the
   BOM). Is fixing passive targets to walls and catwalk rails acceptable, and is a one-time survey
   by a metrology crew a fair assumption for an installed system?

3. **How the 3 mm coverage test samples the object.** Our evaluator samples the object surface by
   area and counts a sample as covered when an output point lies within 3 mm. Surfaces that no
   sensor can ever see (the underside of a part resting on the floor, the inside of a closed box)
   are counted as not covered, and we report coverage over the observable surface next to it. Is
   that how the judges' evaluator treats unobservable surface?
