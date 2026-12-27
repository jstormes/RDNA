# Running the standard test, version 1.0

`run.py` measures LLM speed on one AMD GPU. The product is a **SOLID** result: the word `run.py`
prints when the machine and engine match their files, all rounds finished and every speed is within ±3%.

- `config.json` defines the **test**. `setups/*.json` each define one **setup**: an engine, its version
  and flags. The **baseline** is the llama.cpp setup, and the default.
- [README.md](README.md) has the preparation steps and the reason for each choice. Read it before preparing
  a machine or changing the test, and its "Testing another engine" section before using any setup other
  than the baseline.

## Steps

1. **Get the user's go-ahead for this machine.** The test takes the GPU for 15–65 minutes, and these
   machines often serve other people. Done when the user has agreed to the run and to stopping whatever
   is using the GPU.
2. **Match the system file to the hardware.** Compare CPU, GPU and memory with `systems/<name>.json`;
   get memory speed and channels from `sudo dmidecode -t 17` or the user. An iGPU system needs at least
   64 GB of memory; with less, stop and tell the user it is outside the project's scope. The R9700, a
   discrete card, is the only exception. Done when every field is confirmed, none assumed.
3. **`run.py check`.** Note each setting's current value before changing it. Done when it prints `Ready.`
4. **`run.py run --quick`.** Done when every arm shows PP and TG. For the baseline, the MTP arm's saved
   rows must also have `draft_n` above 0. Its NOT SOLID verdict is expected.
5. **`run.py run`.** Start it in the background and leave the machine idle until it exits: builds,
   downloads and large file reads all change the numbers. Done when it prints a verdict.
6. **Restore the machine.** Put back every service and setting from steps 1 and 3. Done when each one is
   confirmed, including that a stopped LLM server answers requests again.
7. **Report.** Give the verdict, any reasons, and the `run.py report` table. Results are ready to commit
   when the user asks.

## Rules

- **Problems in `check` belong to the user.** Another process on the GPU may be someone's work: name it
  and ask before stopping it. A boot option such as `amd_iommu=off` needs their decision and a reboot.
- **`--allow` is for tests the user wants to be non-standard.** It is recorded and the result is NOT SOLID.
- **Quote speeds only from full runs, and always with their verdict.** Keep NOT SOLID results and
  explain them; choosing the best of several runs would bias the numbers.
- **Results files are measurements.** To correct one, run the test again.
- **Name the engine with every speed**, including its version and backend. "Lemonade" is incomplete until
  it names the backend that did the work.
- **Judge another engine against the baseline on the same machine.** Run the baseline there first if it has
  no SOLID result. State it whenever "Same model file" is `NO`.
- **Setup files hold confirmed facts.** Get versions and flags from the running engine or its logs. When one
  can't be confirmed, ask the user.
- **A version with published results is frozen.** A change to `config.json`, or to how `run.py` measures
  or averages, goes in a copy of this folder named for the next version, with `test_version` to match.
  Setups with published results are frozen too; new engines and versions get new files.
  Compare results only within one version.
- **The repository is public.** Commit results JSON; keep host names, addresses and `logs/` out.

## When something fails

| Symptom | Likely cause |
|---|---|
| `Only N GiB went onto the GPU being monitored` | `--device` and `--render-minor` point at different cards |
| `exited while loading` | Read the log it names; usually too little GPU memory |
| `measured … but the engine reports …` | The server batches its streamed output, or something slows the connection |
| Wide interval on all speeds | Heat, power limits or background work: compare `mhz`, `watts` and `temp_c` across rounds |
| Wide interval on MTP only | Compare `draft_accepted` / `draft_n` across rounds; with temperature 0 it should barely move |
| PP several times too low on one chip | Driver or shader problem: record it as a finding; tuning variables are outside the standard |

After editing `run.py`, prove it with `check` and `--quick` before a full run.
