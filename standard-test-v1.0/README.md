# The RDNA standard test, version 1.0

One fixed test for local LLM speed on AMD RDNA hardware. **The baseline is llama.cpp v1.2.0 with
Vulkan.** Every system runs it with the same model file and settings, so the results can be compared
directly. If you have the same hardware, you should be able to reproduce our numbers.

Other engines, such as Lemonade or Gufo, can run the same test and be compared with the baseline. See
[Testing another engine](#testing-another-engine).

It measures:

- **Prompt processing (PP):** reading an 11,000-token and a 43,000-token prompt with nothing cached.
- **Token generation (TG):** writing 256 tokens for each of five fixed prompts, and 128 tokens after
  the 43,000-token prompt.

The baseline runs everything twice: **plain**, and with **MTP** speculative decoding, where the model drafts tokens
ahead and then checks them. Plain shows the hardware most clearly. MTP is how you would normally
use the model.

## What you need

- Linux with an RDNA 3, 3.5 or 4 GPU and the `amdgpu` driver
- Python 3.10 or newer; no packages to install
- 40 GB of disk space for the two model files
- **iGPU systems: at least 64 GB of memory**, with about 30 GiB of it free for the GPU. We don't test iGPUs
  with less. The R9700 is the exception: a discrete card with 32 GB of its own, included as a standalone
  demo of the top of our lab.
- The machine to yourself for the length of the test

## Set up

### 1. Build llama.cpp

The version is pinned to `v1.2.0` (commit `7b923e6`). The baseline's version, build commands and every
flag are in [setups/llama.cpp-v1.2.0-vulkan.json](setups/llama.cpp-v1.2.0-vulkan.json). On Ubuntu:

```bash
sudo apt install build-essential cmake git glslc libshaderc-dev libvulkan-dev mesa-vulkan-drivers vulkan-tools
git clone --depth 1 --branch v1.2.0 https://github.com/ggml-org/llama.cpp llama.cpp-v1.2.0
cd llama.cpp-v1.2.0
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON -DGGML_NATIVE=ON -DLLAMA_CURL=OFF
cmake --build build -j$(nproc) --target llama-server
build/bin/llama-server --version
build/bin/llama-server --list-devices
```

Vulkan is the baseline because it runs on every GPU here. ROCm is a separate setup.

### 2. Download the models

The addresses and checksums are in [config.json](config.json). From this folder:

```bash
mkdir -p ~/rdna-models
python3 -c "import json; [print(m['url']) for m in json.load(open('config.json'))['models'].values()]" \
  | wget -c -P ~/rdna-models -i -
```

The test checks both files before it starts, and refuses to run with different ones.

### 3. Prepare the machine

- **Plug in** and choose performance mode: `powerprofilesctl set performance`.
- **Leave the GPU performance level on `auto`**, the default. Forcing it high made one of our laptops
  generate more slowly.
- **Close other GPU programs**, including other LLM servers and image generators.
- **iGPUs only: boot with `amd_iommu=off`.** All our iGPU tests use it, because it noticeably speeds
  up memory access. It also disables the NPU and removes protection against rogue devices reading
  memory, so you may want to undo it afterwards. To test with the IOMMU on, use `--allow iommu`.
- **iGPUs only: let the GPU use enough memory.** If the check reports too little, raise the limit with
  kernel options. Our 64 GB system uses `amdgpu.gttsize=57344 ttm.pages_limit=14680064`, which is
  56 GiB.

### 4. Describe your system

Files for our four systems are in [systems/](systems/). For another machine, copy the closest one
and edit it. Be exact about memory: size, number of sticks, speed and channels. The script can't
detect those without root, and bandwidth matters most for generation. `sudo dmidecode -t 17` shows them.

## Run it

```bash
./run.py check --system systems/890m.json --server PATH/llama-server --models ~/rdna-models
./run.py run --quick --system systems/890m.json --server PATH/llama-server --models ~/rdna-models
./run.py run --system systems/890m.json --server PATH/llama-server --models ~/rdna-models
./run.py report
```

1. **`check`** looks for anything that would spoil the test. It doesn't load the model.
2. **`run --quick`** takes a few minutes and proves the setup works. It never counts as a result.
3. **`run`** is the full test.
4. **`report`** prints a table of all saved results.

Use `--device` if your GPU isn't `Vulkan0`. With two identical cards, also give `--render-minor`.

Expected time for a full run, estimated from earlier speeds:

| GPU | Time |
|---|---:|
| 780M, 890M | about 1 hour |
| Strix Halo 8060S | about 25 minutes |
| R9700 | about 15 minutes |

## Testing another engine

The test and the engine are kept apart:

| | Where | Can it change? |
|---|---|---|
| **The test:** model, prompts, rounds | `config.json` | Only in a new version of the test |
| **The engine setup:** engine, version, backend, build, flags | One file each in `setups/` | Add as many as you like |

Choose a setup with `--setup`. Without it, you get the llama.cpp baseline.

**Another llama.cpp version or backend, such as ROCm:** copy the baseline file, then change its name,
version, commit, backend, build commands and `device_prefix` (such as `ROCm`), and set `baseline` to
`false`. The script starts the server itself, as it does for the baseline.

**Any other engine, such as Lemonade or Gufo:**

1. Copy [setups/TEMPLATE-external.json](setups/TEMPLATE-external.json) and fill in every field,
   including the exact version and how to start it. The script refuses a file with gaps.
2. Start the engine yourself, with the model loaded, room for 64K tokens of context and thinking off.
   Use a q8_0 KV cache if it has one.
3. Run the test with `--setup setups/YOUR-FILE.json`. `--server` and `--models` aren't needed.

The engine must offer a streaming, OpenAI-style chat API that reports token counts. If it needs different
options, for example to turn thinking off, put them in `request_extra`.

For Lemonade, name both parts: Lemonade's version, and the backend it uses with that backend's version.
Lemonade can run llama.cpp too, so "Lemonade" alone doesn't say what was tested. Gufo is one of its
backends, and Lemonade currently offers it only on Strix Halo (`gfx1151`).

**What makes the comparison fair**

- **One stopwatch.** The script times every engine from outside, from the request to the first and last
  token. If the engine reports its own speeds, they are saved as a cross-check, and a gap over 5% makes
  the result NOT SOLID.
- **The model file is checked.** Some engines need their own format. Those results say `NO` under "Same
  model file" in the report, because part of any difference may come from the model file.
- **Some differences remain.** The script restarts llama.cpp for every round, but not an engine it didn't
  start. It also can't check that engine's settings, so the setup file has to be accurate.

## Reading the results

Each run saves one JSON file in [../Qwen4-35B-A3B/results/](../Qwen4-35B-A3B/). It holds the summary,
every single measurement, and the full setup: the engine with its version, build and flags, plus the
hardware, driver and kernel options. It leaves out the server's address, the machine's name, user name and full kernel command line. Server logs stay in
`logs/`, which isn't committed, because they contain local file paths.

The run ends with a verdict:

- **SOLID** means the machine and engine were set up as described, all five rounds completed, and every speed pinned down to within
  ±3% (95% confidence interval).
- **NOT SOLID** lists the reasons. Fix them and run again.

SOLID means the numbers are repeatable on that machine. It doesn't cover differences between two
machines of the same model, such as cooling.

## Why the test works this way

| Choice | Reason |
|---|---|
| q8_0 KV cache on every system | Earlier runs mixed q8_0 and f16, so systems weren't doing identical work |
| Same MTP draft file everywhere, checked by checksum | Two versions exist, and the newer one drafts better |
| Temperature 0 and fixed prompts | Keeps the text, and so the MTP acceptance rate, as steady as possible |
| Five kinds of prompt | MTP speed depends on the text: code is easier to draft than prose |
| 64K context | Fits the longest prompt on every system, including a 32 GB card |
| n-gram table (`per_layer_token_embd`) in system memory | Without this the model doesn't fit a 32 GB card |
| No image support loaded | It isn't tested, and it uses memory |
| Plain and MTP alternate, and swap order each round | Slow drift in speed then affects both equally |
| Round 0 is recorded but not counted | It warms up the machine and loads the model file into memory |
| Tuning variables such as `GGML_*` and `RADV_*` are removed | A leftover setting would silently change the test |

**These results can't be mixed with our December 21, 2026 numbers.** Those used temperature 1.0,
fewer runs, and ROCm on the R9700.

## Changing the test

Each version of the test has its own folder, and its results are only comparable with each other. Once
a version has published results, it stays as it is, so that anyone can still repeat them.

To change what is measured or how, copy this folder to the next version, such as `standard-test-v1.1`.
Set the same number in `test_version` in its [config.json](config.json), update the documents, and run
every system again. Adding an engine setup doesn't need a new version. `report` only shows results from its own version.
