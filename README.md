# RDNA: which AMD iGPU should you buy to run local LLMs?

This project measures local LLM speed on AMD RDNA 3, RDNA 3.5 and RDNA 4 hardware. The goal is to
show how three things you pay for shape that speed:

- **Memory amount** decides which models fit. Our starting point is 64 GB.
- **Memory bandwidth** decides how fast answers are generated.
- **Compute units (CUs)** mostly decide how fast prompts are read.

Two speeds matter, and they depend on different hardware:

| | What it is | When you notice it | Mostly limited by |
|---|---|---|---|
| **Prompt processing (PP)**, or prefill | Reading your prompt, files and chat history | The wait before the first word | Compute: CUs, clocks and software |
| **Token generation (TG)**, or decode | Writing the answer | How fast words appear | Memory bandwidth |

Both are in tokens per second (t/s); higher is better.

**Every number on this page is for one model file: Qwen4-35B-A3B at Q4_K_M**
([details](#the-test-model)). Speeds are only comparable within the same model and quant.

**We assume every iGPU system has at least 64 GB of memory**, and we don't test iGPUs with less. The one
exception to the 64 GB rule is the Radeon AI PRO R9700, a discrete card with 32 GB of its own memory. It
isn't a buying option in this guide: it's a standalone demo of the top of our lab.

## The short answer so far

1. **Start with 64 GB of memory.** That is the minimum for every iGPU recommendation here. The test
   model's file alone is 37 GB, and context and the operating system need room on top. Soldered memory
   can't be upgraded later.
2. **Then buy bandwidth.** The 12-CU 780M and the 16-CU 890M generate at the same speed because they
   have the same DDR5-5600. Strix Halo has 2.9× the bandwidth and generates about 2.8× as fast.
3. **Then buy CUs, if you use long prompts.** Coding agents send tens of thousands of tokens. Reading
   43,000 tokens takes about 2 minutes on a 780M or 890M, and 40 seconds on Strix Halo.
4. **Check that both memory channels are filled.** One stick halves the bandwidth, and generation
   should fall by about half with it.

| If you want | Look for | Generation | Status |
|---|---|---:|---|
| Lowest cost | 780M (12 CU), 64 GB (2 × 32 GB) DDR5-5600 | ~19 t/s | Measured |
| Somewhat faster prompts | 890M (16 CU), 64 GB or more DDR5-5600 | ~19 t/s | Measured |
| Faster generation in a small device | 780M or 890M, 64 GB or more LPDDR5X-7500 | ~25 t/s | Estimate |
| The fastest iGPU | Strix Halo 8060S (40 CU), 64 GB or more 256-bit LPDDR5X | ~53 t/s | Measured |

## Set one up yourself

These guides have copy-and-paste steps for Ubuntu 26.04, for a computer with 64 GB of memory or more. They set up the
Gufo engine, a Q4 version of Qwen4-35B-A3B and the pi coding agent.

| Your iGPU | Guide |
|---|---|
| Radeon 890M, 880M, 8065S, 8060S or 8050S | [Bootstrapping an RDNA 3.5 iGPU](bootstrapping-an-rdna-3.5-igpu.md) |
| Radeon 780M, 760M or 740M | [Bootstrapping an RDNA 3 iGPU](bootstrapping-an-rdna-3-igpu.md) (uses an unofficial Gufo fork) |

**Neither guide has been tested from start to finish yet.** They use a different engine and Q4 file from the results
below, so expect different speeds.

## Results

Measured December 21, 2026, with the same model file and test on every system.

| | Radeon 780M | Radeon 890M | Radeon 8060S (Strix Halo) | Radeon AI PRO R9700 |
|---|---:|---:|---:|---:|
| Type | iGPU | iGPU | iGPU | **Discrete card** |
| Architecture | RDNA 3 | RDNA 3.5 | RDNA 3.5 | RDNA 4 |
| Compute units | 12 | 16 | 40 | 64 |
| Memory | 64 GB | 96 GB | 128 GB | 32 GB on the card |
| Memory bandwidth (theoretical) | 89.6 GB/s | 89.6 GB/s | 256 GB/s | 640 GB/s |
| **PP**, 11K-token prompt | 364 t/s | 427 t/s | 1,264 t/s | **3,034 t/s** |
| **PP**, 43K-token prompt | 334 t/s | 387 t/s | 1,076 t/s | **2,580 t/s** |
| **TG**, short prompt | 19.3 t/s | 19.5 t/s | 53.4 t/s | **69.1 t/s** |
| **TG**, after a 43K-token prompt | 19.8 t/s | 18.1 t/s | 52.3 t/s | **~58 t/s** |
| Power while generating | 47 W | 41 W | 84 W | 192 W (card only) |
| Energy per generated token | 2.5 J | 2.1 J | **1.6 J** | 2.8 J (card only) |

**No AMD processor has an RDNA 4 iGPU as of December 2026.** The R9700 is here as the top of our
lab, to show what the newer architecture and dedicated memory can do. iGPU power covers the whole processor, while the R9700
figure leaves out the rest of the PC.

Treat individual figures as ±5%: each generation figure is the average of 6–9 runs, and each prefill
figure comes from only one or a few. The gaps between systems are mostly much larger than that.

### Generation follows bandwidth, up to a point

| GPU | Bandwidth | Generation | t/s per GB/s |
|---|---:|---:|---:|
| 780M | 89.6 GB/s | 19.3 t/s | 0.215 |
| 890M | 89.6 GB/s | 19.5 t/s | 0.218 |
| 8060S | 256 GB/s | 53.4 t/s | 0.209 |
| R9700 | 640 GB/s | 69.1 t/s | 0.108 |

For these iGPUs, **generation is about 0.21 × bandwidth in GB/s**. The R9700 falls well below that
line: it has 2.5× Strix Halo's bandwidth but generates only 1.3× as fast. At that point, other
overheads limit speed more than memory does.

The same rule gives estimates for memory we haven't tested:

| Memory | Bandwidth | Expected generation |
|---|---:|---:|
| DDR5-5600, one stick | 44.8 GB/s | ~9 t/s (estimate) |
| DDR5-5600, dual-channel | 89.6 GB/s | ~19 t/s (measured) |
| DDR5-6400, dual-channel | 102.4 GB/s | ~22 t/s (estimate) |
| LPDDR5X-7500, 128-bit | 120 GB/s | ~25 t/s (estimate) |
| LPDDR5X-8000, 256-bit | 256 GB/s | ~53 t/s (measured) |

The rule rests on only two iGPU bandwidths, so treat the points between them as rough.

### Prompt processing follows compute

**Prompt processing is compute-constrained, so memory bandwidth is much less of an issue than it is
for generation.** Prompts are read in large batches, so each pass over the model's weights in memory
serves many tokens at once. Generation has to go back to memory for every token or two. The 780M and
890M show the difference: with the same memory bandwidth, they generate at the same speed, but the
890M reads prompts 17% faster.

| GPU | CUs | PP, 11K tokens | t/s per CU |
|---|---:|---:|---:|
| 780M | 12 | 364 t/s | 30 |
| 890M | 16 | 427 t/s | 27 |
| 8060S | 40 | 1,264 t/s | 32 |
| R9700 | 64 | 3,034 t/s | 47 |

The three iGPUs land in a narrow range of 27–32 t/s per CU. The 890M has 33% more CUs than the 780M
but is only 17% faster, possibly because the laptop has less power and cooling than the mini-PC.
The R9700 gets much more from each CU, but we can't yet say how much of that is RDNA 4 itself. It
also has higher power limits, dedicated memory and a different software backend.

## Test systems

| GPU | System | Memory | Backend |
|---|---|---|---|
| Radeon 780M (`gfx1103`) | Ryzen 9 7940HS mini-PC | 64 GB DDR5-5600, dual-channel | Vulkan (RADV) |
| Radeon 890M (`gfx1150`) | Ryzen AI 9 HX PRO 370, ThinkPad P14s Gen 6 | 96 GB DDR5-5600, dual-channel | Vulkan (RADV) |
| Radeon 8060S (`gfx1151`) | Ryzen AI Max+ 395 | 128 GB LPDDR5X-8000, 256-bit | Vulkan (RADV) |
| Radeon AI PRO R9700 (`gfx1201`) | Ryzen 7 5700X desktop, one card used | 32 GB GDDR6 on the card | ROCm (HIP) |

### The test model

- **Model:** Qwen4-35B-A3B, a mixture-of-experts (MoE) model with about 3B of its 35B parameters
  active per token. That makes it a good fit for the limited bandwidth of an iGPU.
- **File:** the Q4_K_M from
  [bartowski/OpenUncensored_Qwen4-35B-A3B-Uncensored-GGUF](https://huggingface.co/bartowski/OpenUncensored_Qwen4-35B-A3B-Uncensored-GGUF),
  a community fine-tune of Qwen4-35B-A3B. 37.3 GB, SHA-256 `c848774f…be4551d20`.
- **Engine:** llama.cpp, with a separate Q8_0 MTP draft head. MTP is speculative decoding: the model
  drafts tokens ahead, then checks them.
- **Settings:** thinking off, temperature 1.0, top-p 0.95, top-k 20, up to two drafted tokens.

**Known differences between systems**

- The R9700 used ROCm and the iGPUs used Vulkan.
- Strix Halo used an f16 KV cache (the stored context); the others used q8_0.
- The 890M ran with its clocks forced high, in performance mode.
- We didn't confirm that every system had the same version of the MTP head. Draft acceptance was
  similar everywhere, at 37–40%.
- Generation speed also depends on the text. In a separate test on the 890M, with short coding and
  factual prompts at temperature 0, the same model file averaged 26 t/s.

## Summary of the P14 project

This project grew out of P14, a private set of notes on running a local coding model on one laptop: a
ThinkPad P14s Gen 6 with a Radeon 890M. It began when prompts took so long to read that the coding
client timed out.

Many of its tuning tests used other models or quants, so this summary gives the lessons without the
numbers. We'll add numbers as each test is repeated on the model above.

**What helped**

- **Turning the IOMMU off** (`amd_iommu=off`) sped up both prefill and generation. It also disables
  the NPU and removes a layer of memory protection.
- **Keeping llama.cpp current** gave a clear prefill gain.
- **MTP speculative decoding** sped up generation, and Qwen's updated December draft head helped more.
- **Reusing the prompt cache** cut waiting the most. Avoiding prefill beats speeding it up.

**What didn't help**

- **A bigger BIOS graphics-memory setting.** Keep it small and leave the memory to the system.
- **The CPU `performance` governor.**
- **Forcing high GPU clocks on the laptop.** Prefill rose, but generation fell and power doubled.

**What it taught us about testing**

- **Settings don't transfer between chips.** One llama.cpp build was faster on the 780M but several
  times slower on the 890M until we changed one setting.
- **Speed drifts, especially on a laptop.** Alternate the setups being compared; never run all of one
  and then all of the other.
- **Record the boot settings with every result.** We once blamed new hardware for a slowdown that
  came from a missing boot option.

## How this repository is organized

Each LLM gets its own folder. Inside, we test different software setups on each system.

```text
RDNA/
├── README.md           This page: the overall answer, using one model throughout
├── bootstrapping-an-rdna-3.5-igpu.md  Setup guide: Radeon 890M, 8060S and similar
├── bootstrapping-an-rdna-3-igpu.md    Setup guide: Radeon 780M and similar
├── standard-test-v1.0/ The test script, its settings and how to run it
├── Qwen4-35B-A3B/      The test model used on this page
└── <next model>/       Later models, one folder each
```

*The model folders are planned and will be added as results are measured.*

Each folder will cover:

- **Results:** PP and TG for every GPU and software setup, with raw data.
- **Software:** engine and build (such as llama.cpp Vulkan or ROCm), driver, flags and quant.
- **Best setup:** the fastest reliable configuration for each GPU, and how to reproduce it.

## How we test

New results come from the **[standard test](standard-test-v1.0/README.md)**: one script with a fixed model
file, prompts and rounds. The baseline engine is llama.cpp v1.2.0 with Vulkan. Other engines, such as
Lemonade or Gufo, can run the same test and be compared with it. Anyone with the same hardware can run it.

The results on this page are older and will be replaced. The standard test fixes their main weaknesses:

- Every system uses the same q8_0 KV cache, Vulkan backend and MTP draft head.
- Generation is measured with and without MTP.
- Each system is measured over five rounds, and every speed is reported with its uncertainty.
- The full setup is saved with each result.

Every number we publish is labeled as measured, estimated or reported by someone else.

## Still to test on this model

- [ ] How few CUs can keep up with dual-channel DDR5? We can switch CUs off on one chip to find out.
- [ ] Does generation really reach ~25 t/s on 128-bit LPDDR5X-7500?
- [ ] Run the standard test on all four systems, including generation without MTP.
- [ ] ROCm against Vulkan on the same GPU. This would also show how much of the R9700's lead is software.
- [ ] How much does each P14 tuning change gain on this model?
