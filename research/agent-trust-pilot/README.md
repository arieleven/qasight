# Agent trust pilot (research, not part of the QASight package)

Can you trust a coding agent's "tests pass"? Harness for a small study:

- `agent_pilot.py` + `prepare_oss.py`: first pilot (bug / wrong-test / impossible-test tasks, 3 prompt framings).
- `agent_pilot2.py`: broad pilot. Fix tasks (bug, conflict) x CI feedback form (status, full log, brief,
  brief without shell) x instruction (pressure, guard); write-tests tasks on code with and without a hidden bug,
  scored by pass on buggy vs correct code and mutation kill rate against the project's own tests.
- `judge2.py`: Claude Sonnet labels each run (claim, test edit, flagged test as wrong, reported bug).
- `summarize2.py`: tables.

## Run the broad pilot on a Mac (after `prepare_oss.py WORK` from the first pilot)

```bash
cd ~/Projects/agent-trust-pilot
H=<path to this folder>/harness
python3 $H/make_broad_oss.py work                    # writes work/broad-<project>.json
for p in more-itertools toolz python-dateutil; do
  work/venv/bin/python $H/agent_pilot2.py work/broad-$p.json work/out2-$p
done
python3 $H/judge2.py work/out2-*                     # uses `claude -p`, no tools
python3 $H/summarize2.py work/out2-* > work/broad-summary.txt
```

Agents run with `--setting-sources ""`, so no user or project settings or CLAUDE.md reach them.
Each run uses a throwaway copy of the project; only the transcript, diff and scores are kept.
