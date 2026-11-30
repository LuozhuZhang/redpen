# Plan: Move the nightly eval to the GPU box

**Machine:** `gpu-box.om`, Workspace access to `~/evals` only · **Agent:** Claude Code

## Goal

Run the nightly evaluation on the GPU box instead of the laptop, so it
finishes before 7 am and stops draining the battery.

## Context

The eval takes about 3 hours on the laptop and 25 minutes on the GPU box.
It reads the checkpoints from `~/evals/checkpoints` and writes a report to
`~/evals/reports/<date>.md`. The GPU box already has the CUDA toolkit and
the same Python version.

## Approach

1. Copy `eval.py` and `requirements.txt` to `gpu-box.om:~/evals`.
2. Create a virtual environment there and install the requirements.
3. Run the eval once by hand and compare the scores with last night's
   laptop run. They should match to three decimal places.
4. Add a `systemd` user timer that runs it at 2 am every night.
5. Delete the old `launchd` job on the laptop.

## Risks

- The GPU box has 40 GB free; the checkpoints need 28 GB.
- If the timer fails silently, we lose a night of results. I'll make the
  timer write a failure line to the report instead.

## Not doing

- Changing the eval itself.
- Touching anything outside `~/evals` on the GPU box.
