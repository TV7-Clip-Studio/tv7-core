# Local post-production workflows

Use the source and frame rate to establish the beat map before choosing cues. A beat identifies what changes on screen and what the audience needs to hear. Save a quiet reference and one variation with the same source cuts. Each variation records its exact frame, length and amount for every cue in the portable edit plan.

| Workflow | Picture decisions | Sound decisions |
|---|---|---|
| Cold open and payoff | Open on visible action. Move to the title after the hook. Keep the final payoff long enough to read. | Use the original hit at the open, a transition cue into the title, and a distinct sound for the payoff. |
| Readable action | Keep the action, contact and result together. Use a short trail or accent on the motion, then return to the full view for the result. | Reinforce contact with one Foley cue. Use an ambience bed where it helps bridge adjacent shots. |
| Reaction cut | Establish what is being reacted to. Cut at the first clean reaction frame and hold through the response. | Duck the preceding beat with a short ramp. Restore a mixed source track before the response, or use separate stems to duck music while preserving dialogue. |

Use the frame-timed presets in [workflows.json](../../examples/portable-edit/workflows.json) with the neutral fixture. On that fixture, render the default cut, then try a six-frame trail at frame 8, a short duck ending at the reveal at frame 45, and a chime at frame 90. Check the result with sound on and muted. Change timing before adding more effects if the action is hard to follow.

The Core renderer supports synthetic footstep, metal tick and room tone cues, along with impacts, sweeps, chimes, audio ducks, borders, trails and punch-ins. See the [portable edit contract](portable-edit.md) for the interchange format. FCPXML exports cuts and inserted stills. Keep the MP4 alongside it as the effects reference.

A reviewer packet should include the brief, frame rate, cut and cue timings, intended audio roles, and checksums of the exact candidate files. Record what the reviewer could watch and hear. Request timecoded changes and retain the baseline for comparison.
