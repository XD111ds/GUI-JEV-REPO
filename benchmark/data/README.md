# OSWorld-JEV tasks

The [manifest](manifest.json) lists 129 tasks. Each entry points to `SUITE/tasks/ID/`: `task.json` contains the instruction, `setup.json` the initialization, and `evaluator.json` the native grading specification. Use the [repository quick start](../../README.md) to prepare the images and run the full manifest without retries.

For manual setup and scoring on a fresh benchmark desktop, run from this directory:

```bash
python -B task.py setup shopping/E01 --container FRESH_DESKTOP --state /tmp/episode.json
python -B task.py evaluate shopping/E01 --state /tmp/episode.json --end-reason terminate:success
```

Pass the actual end reason. For configuration-settings tasks, call `observe` with the same task and state after each action. Non-business desktops are caller-owned.

Business tasks provision their own desktop, applications and databases:

```bash
python -B task.py setup business-flow/GL-M2 --state /tmp/business-episode.json
python -B task.py evaluate business-flow/GL-M2 --state /tmp/business-episode.json --end-reason terminate:success
python -B task.py close business-flow/GL-M2 --state /tmp/business-episode.json
```

Use a new state path per episode and always close a manually created business episode, including after an error. The batch runner handles this automatically. Keep state outside the dataset.

GL-M2 and PK-M2 distinguish overdue from upcoming deadlines. Inside their declared date window the original timestamps are used exactly. Outside that window, setup shifts the seed timestamps and expected dates by the same number of days relative to the reference date. Scoring uses the date recorded at setup; the host clock is never changed.

The controller dependencies include FFmpeg 7.0.2 for visual scoring. See the [runtime guide](../runtime/) and [media credits](visual-edit/attribution.json).
