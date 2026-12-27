#!/usr/bin/env python3
"""RDNA standard test: prompt processing (PP) and token generation (TG) for one GPU.

  run.py check  --system systems/890m.json --server PATH --models DIR   preflight only, loads nothing
                [--setup setups/NAME.json]   the engine; the default is the llama.cpp baseline
  run.py run    (same options)                                          the full test
  run.py report                                                         Markdown table of saved results

config.json defines the test, and setups/ the engines it runs on. Python 3.10+ standard library only.
"""
import argparse, datetime, glob, hashlib, json, math, os, platform, random, re, signal
import statistics, subprocess, sys, threading, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(HERE, "setups", "llama.cpp-v1.2.0-vulkan.json")
RESULTS = os.path.join(HERE, "..", "Qwen4-35B-A3B", "results")
LOGS = os.path.join(HERE, "logs")
GIB = 1024 ** 3
# two-sided 95% t values by degrees of freedom
T95 = {1: 12.71, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}
# only tuning-related kernel options are saved; the full command line can identify a machine
CMDLINE_KEEP = re.compile(r"^(amd_iommu|iommu|amdgpu\.|ttm\.|mitigations|amd_pstate|transparent_hugepage|pcie_aspm)")
# variables that would silently change the test
ENV_DROP = re.compile(r"^(GGML_|LLAMA_|RADV_|AMD_|MESA_|VK_|HSA_|HIP_|ROCR_|GPU_)")


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def number(path):
    value = read(path)
    return int(value) if value and value.lstrip("-").isdigit() else None


def command(*args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        return (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------- hardware

class Gpu:
    """One amdgpu device, found by gfx target through the kernel's KFD topology."""

    def __init__(self, target, render_minor=None):
        found = []
        for node in sorted(glob.glob("/sys/class/kfd/kfd/topology/nodes/*")):
            props = dict(l.split() for l in (read(node + "/properties") or "").splitlines() if len(l.split()) == 2)
            v = int(props.get("gfx_target_version", 0))
            if not v:
                continue
            name = "gfx%d%x%x" % (v // 10000, v // 100 % 100, v % 100)
            minor = int(props["drm_render_minor"])
            if name == target and render_minor in (None, minor):
                found.append((minor, int(props["simd_count"]) // max(int(props["simd_per_cu"]), 1)))
        if not found:
            sys.exit(f"No {target} GPU found. Check gfx_target in the system file, and --render-minor if given.")
        if len(found) > 1:
            sys.exit(f"Several {target} GPUs: pick one with --render-minor {'|'.join(str(m) for m, _ in found)}")
        self.minor, self.cus = found[0]
        self.dev = f"/sys/class/drm/renderD{self.minor}/device"
        self.hwmon = (glob.glob(self.dev + "/hwmon/hwmon*") or [""])[0]

    def used(self):
        return (number(self.dev + "/mem_info_vram_used") or 0) + (number(self.dev + "/mem_info_gtt_used") or 0)

    def sample(self):
        power = number(self.hwmon + "/power1_average")
        if power is None:
            power = number(self.hwmon + "/power1_input")
        clock, temp = number(self.hwmon + "/freq1_input"), number(self.hwmon + "/temp1_input")
        mclk = re.search(r"(\d+)Mhz \*", read(self.dev + "/pp_dpm_mclk") or "", re.I)
        return {"t": time.time(), "busy": number(self.dev + "/gpu_busy_percent"),
                "watts": power / 1e6 if power is not None else None,
                "mhz": clock / 1e6 if clock is not None else None,
                "temp_c": temp / 1e3 if temp is not None else None,
                "mclk_mhz": int(mclk.group(1)) if mclk else None}


class Sampler(threading.Thread):
    def __init__(self, gpu):
        super().__init__(daemon=True)
        self.gpu, self.rows, self.stopping = gpu, [], threading.Event()

    def run(self):
        while not self.stopping.wait(0.5):
            self.rows.append(self.gpu.sample())

    def average(self, start, end):
        rows, out = [r for r in self.rows if start <= r["t"] <= end], {}
        for key in ("watts", "mhz", "mclk_mhz", "temp_c"):
            values = [r[key] for r in rows if r[key] is not None]
            if values:
                out[key] = round(statistics.mean(values), 1)
        return out


def mem_available():
    m = re.search(r"MemAvailable:\s+(\d+)", read("/proc/meminfo") or "")
    return int(m.group(1)) * 1024 if m else 0


def on_ac():
    supplies = [p for p in glob.glob("/sys/class/power_supply/*") if read(p + "/type") == "Mains"]
    return not supplies or any(read(p + "/online") == "1" for p in supplies)


def iommu_on():
    return bool(glob.glob("/sys/kernel/iommu_groups/*"))


# ---------------------------------------------------------------- preflight

def sha256(path):
    """Hash a file, remembering the answer until the file changes."""
    st, cache_path = os.stat(path), os.path.join(LOGS, "sha256-cache.json")
    key = f"{os.path.realpath(path)}:{st.st_size}:{st.st_mtime_ns}"
    cache = json.loads(read(cache_path) or "{}")
    if key not in cache:
        print(f"  hashing {os.path.basename(path)} ...", flush=True)
        with open(path, "rb") as f:
            cache[key] = hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _hash(f)
        os.makedirs(LOGS, exist_ok=True)
        with open(cache_path, "w") as f:
            json.dump(cache, f)
    return cache[key]


def _hash(f):
    h = hashlib.sha256()
    while chunk := f.read(1 << 22):
        h.update(chunk)
    return h.hexdigest()


def load_setup(path):
    setup = json.loads(read(path) or "null")
    if not setup:
        sys.exit(f"Cannot read {path}")
    if "FILL IN" in json.dumps(setup):
        sys.exit(f"{path} still has FILL IN fields. A result is only useful if the setup can be repeated.")
    if setup["start"] == "external" and setup["arm"] not in ("plain", "mtp"):
        sys.exit(f"{path}: arm must be plain or mtp")
    return setup


def setup_title(setup):
    return f"{setup['engine']} {setup['version']}, {setup['backend']}" + (" (baseline)" if setup["baseline"] else "")


def preflight(cfg, setup, system, gpu, args):
    """Return [(name, problem)] for everything that would make the numbers non-standard."""
    bad, managed = [], setup["start"] == "managed"
    if managed:
        for role, m in cfg["models"].items():
            path = os.path.join(args.models, m["file"])
            if not os.path.isfile(path):
                sys.exit(f"Missing {role} model: {path}\nDownload it from {m['url']}")
            if sha256(path) != m["sha256"]:
                sys.exit(f"{path} is not the test file: its SHA-256 differs from config.json. Download it again.")
        version = command(args.server, "--version")
        if not version:
            sys.exit(f"Cannot run {args.server}")
        if setup["commit"] not in version:
            bad.append(("build", f"llama-server is not {setup['version']} ({setup['commit']})"))
        if not args.device.startswith(setup["device_prefix"]):
            bad.append(("backend", f"device {args.device} is not {setup['backend']}, which this setup uses"))
    else:
        try:
            with urllib.request.urlopen(setup["url"].rstrip("/") + "/models", timeout=10):
                pass
        except (urllib.error.URLError, OSError) as e:
            sys.exit(f"No server answers at {setup['url']}: {e}. Start it as the setup file describes.")
    if system["gpu_type"] == "igpu" and iommu_on():
        bad.append(("iommu", "the IOMMU is on; the standard for iGPUs is amd_iommu=off"))
    if not on_ac():
        bad.append(("battery", "running on battery"))
    profile = read("/sys/firmware/acpi/platform_profile")
    if profile and profile != "performance":
        bad.append(("profile", f"platform profile is '{profile}', not 'performance'"))
    dpm = read(gpu.dev + "/power_dpm_force_performance_level")
    if dpm != "auto":
        bad.append(("dpm", f"GPU performance level is '{dpm}', not 'auto'"))
    vram_free = (number(gpu.dev + "/mem_info_vram_total") or 0) - (number(gpu.dev + "/mem_info_vram_used") or 0)
    free = vram_free
    if system["gpu_type"] == "igpu":
        gtt_free = (number(gpu.dev + "/mem_info_gtt_total") or 0) - (number(gpu.dev + "/mem_info_gtt_used") or 0)
        free += min(mem_available(), gtt_free)
    need = cfg["min_free_gib"] if system["gpu_type"] == "igpu" else cfg["min_free_gib"] - 2
    if managed and free < need * GIB:
        bad.append(("memory", f"{free / GIB:.1f} GiB free for the GPU, {need} needed: unload other models"))
    busy = []
    for _ in range(10):
        busy.append(number(gpu.dev + "/gpu_busy_percent") or 0)
        time.sleep(0.3)
    if statistics.mean(busy) > 10:
        bad.append(("busy", f"the GPU is already {statistics.mean(busy):.0f}% busy"))
    load = os.getloadavg()[0]
    if load > max(2.0, os.cpu_count() * 0.15):
        bad.append(("load", f"the CPU is busy (load average {load:.1f})"))
    if managed and command("pgrep", "-x", "llama-server"):
        bad.append(("server", "another llama-server is running"))
    return bad


def engine_details(setup, args):
    """What the engine says about itself, next to what the setup file claims."""
    if setup["start"] != "managed":
        return {}
    version = command(args.server, "--version")
    cmake = {}
    for line in (read(os.path.join(os.path.dirname(args.server), "..", "CMakeCache.txt")) or "").splitlines():
        m = re.match(r"(GGML_VULKAN|GGML_HIP|GGML_NATIVE|CMAKE_BUILD_TYPE|GPU_TARGETS):\w+=(.*)", line)
        if m:
            cmake[m.group(1)] = m.group(2)
    return {"version_output": [l for l in version.splitlines() if l.startswith(("version", "built"))],
            "cmake_options": cmake, "device": args.device}


def describe(system, gpu):
    mesa = command("dpkg-query", "-W", "-f=${Version}", "mesa-vulkan-drivers")
    vulkan = re.search(r"driverInfo\s*=\s*(.+)", command("vulkaninfo", "--summary"))
    cpu = re.search(r"model name\s*:\s*(.+)", read("/proc/cpuinfo") or "")
    osname = re.search(r'PRETTY_NAME="?([^"\n]+)', read("/etc/os-release") or "")
    return {
        "compute_units": gpu.cus, "cpu_detected": cpu.group(1) if cpu else None,
        "ram_gib": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB, 1),
        "vram_gib": round((number(gpu.dev + "/mem_info_vram_total") or 0) / GIB, 1),
        "gtt_gib": round((number(gpu.dev + "/mem_info_gtt_total") or 0) / GIB, 1),
        "os": osname.group(1) if osname else None, "kernel": platform.release(),
        "kernel_options": [w for w in (read("/proc/cmdline") or "").split() if CMDLINE_KEEP.match(w)],
        "iommu": "on" if iommu_on() else "off", "on_ac": on_ac(),
        "platform_profile": read("/sys/firmware/acpi/platform_profile"),
        "gpu_performance_level": read(gpu.dev + "/power_dpm_force_performance_level"),
        "mesa_package": mesa if mesa and "no packages" not in mesa else None,
        "vulkan_driver": vulkan.group(1).strip() if vulkan else None,
        "environment_removed": sorted(k for k in os.environ if ENV_DROP.match(k)),
    }


# ---------------------------------------------------------------- the test

def prefill_text(lines, session):
    """Fixed synthetic log text. The session line comes first, so no engine can reuse an earlier prompt."""
    rnd, words = random.Random(7), "auth billing users reports inventory".split()
    body = "\n".join("[%06d] edit /srv/%s/%s_%d.py ok" % (i, rnd.choice(words), rnd.choice(words), rnd.randint(1, 999))
                     for i in range(lines))
    return f"Session {session}.\n" + body + "\nWrite a story about a lighthouse."


def ask(cfg, url, extra, prompt, tokens):
    """Stream one reply and time it from outside, so every engine is measured the same way."""
    body = {"messages": [{"role": "user", "content": prompt}], "max_tokens": tokens, "stream": True,
            "stream_options": {"include_usage": True}, **cfg["request"], **extra}
    req = urllib.request.Request(url + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    first = last = None
    usage, timings, thinking = {}, {}, False
    start_wall, start = time.time(), time.perf_counter()
    with urllib.request.urlopen(req, timeout=1800) as reply:
        for line in reply:
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            now, event = time.perf_counter(), json.loads(line[5:])
            if event.get("error"):
                raise RuntimeError(f"the server returned an error: {event['error']}")
            usage, timings = event.get("usage") or usage, event.get("timings") or timings
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                thinking = thinking or bool(reasoning)
                if delta.get("content") or reasoning:
                    first, last = first or now, now
    if first is None:
        raise RuntimeError("the server returned no text")
    prompt_n = usage.get("prompt_tokens") or timings.get("prompt_n")
    gen_n = usage.get("completion_tokens") or timings.get("predicted_n")
    if not prompt_n or not gen_n:
        raise RuntimeError("the server reports no token counts, so its speed can't be calculated")
    if gen_n < tokens / 2:
        raise RuntimeError(f"asked for {tokens} tokens but got only {gen_n}; the reply is too short to time")
    cached = max(timings.get("cache_n") or 0, (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    row = {"prompt_n": prompt_n, "prompt_ms": round(1000 * (first - start), 2),
           "gen_n": gen_n - 1, "gen_ms": round(1000 * (last - first), 2),  # the first token belongs to the prompt
           "cached_n": cached, "thinking": thinking,
           "draft_n": timings.get("draft_n") or 0, "draft_accepted": timings.get("draft_n_accepted") or 0}
    for ours, theirs in (("engine_pp", "prompt_per_second"), ("engine_tg", "predicted_per_second")):
        if timings.get(theirs):
            row[ours] = round(timings[theirs], 2)
    return start_wall, time.time(), row


class ExternalServer:
    """An engine that is already running, such as Lemonade. It is measured, never started or stopped."""
    gpu_gib = None

    def __init__(self, setup):
        self.url, self.extra = setup["url"].rstrip("/"), {"model": setup["model"], **setup["request_extra"]}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class LlamaServer:
    """The llama.cpp baseline: a fresh llama-server for every arm of every round."""
    extra = {}

    def __init__(self, cfg, setup, args, gpu, arm, log):
        main, mtp = (os.path.join(args.models, cfg["models"][k]["file"]) for k in ("main", "mtp"))
        self.root = f"http://127.0.0.1:{args.port}"
        self.url = self.root + "/v1"
        self.gpu, self.log_path = gpu, log
        flags = ["-m", main, "-dev", args.device, *setup["server_flags"], *setup["arms"][arm]]
        if setup["arms"][arm]:
            flags += ["-md", mtp, "--spec-draft-device", args.device]
        self.argv = [args.server, "--host", "127.0.0.1", "--port", str(args.port), *flags]
        self.env = {k: v for k, v in os.environ.items() if not ENV_DROP.match(k)}

    def __enter__(self):
        before = self.gpu.used()
        self.log = open(self.log_path, "w")
        self.proc = subprocess.Popen(self.argv, stdout=self.log, stderr=subprocess.STDOUT, env=self.env)
        try:
            deadline = time.time() + 900
            while True:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"llama-server exited while loading; see {self.log_path}")
                if time.time() > deadline:
                    raise RuntimeError(f"llama-server did not load in 15 minutes; see {self.log_path}")
                try:
                    with urllib.request.urlopen(self.root + "/health", timeout=3) as r:
                        if r.status == 200:
                            break
                except (urllib.error.URLError, OSError):
                    time.sleep(1)
            self.gpu_gib = round((self.gpu.used() - before) / GIB, 1)
            if self.gpu_gib < 15:
                raise RuntimeError(f"Only {self.gpu_gib} GiB went onto the GPU being monitored: --device is "
                                   "probably a different card. Compare with llama-server --list-devices.")
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.log.close()


def measure(cfg, server, sampler, arm, rnd, emit, quick, stamp):
    ask(cfg, server.url, server.extra, "Say hello.", 8)  # warm-up, not recorded

    def row(test, prompt, tokens):
        start, end, r = ask(cfg, server.url, server.extra, prompt, tokens)
        if test.startswith("prefill") and r["cached_n"] > 0.01 * r["prompt_n"]:
            raise RuntimeError(f"{r['cached_n']} prompt tokens came from a cache; prompt processing must be cold")
        emit({"round": rnd, "arm": arm, "test": test, **r, "gpu_gib": server.gpu_gib, **sampler.average(start, end)})

    for p in cfg["prefill"][:1] if quick else cfg["prefill"]:
        for k in range(1 if quick else p["repeats"]):
            row("prefill_" + p["name"], prefill_text(p["lines"], f"{stamp}-{rnd}-{k}"), p["gen_tokens"])
    prompts = list(cfg["decode_prompts"].items())
    for name, text in prompts[:2] if quick else prompts:
        row("decode_" + name, text, cfg["decode_tokens"])


def summarize(cfg, arms, rows):
    """One value per round, then mean, 95% confidence interval and spread across rounds."""
    out = {}
    for arm in arms:
        mine = [r for r in rows if r["arm"] == arm and r["round"] > 0]
        metrics = {}
        for p in cfg["prefill"]:
            t = "prefill_" + p["name"]
            metrics["pp_" + p["name"]] = (t, "prompt")
            if p["gen_tokens"] > 1:
                metrics["tg_at_" + p["name"]] = (t, "gen")
        metrics["tg"] = ("decode_", "gen")
        out[arm] = {}
        for name, (test, kind) in metrics.items():
            hits = [r for r in mine if r["test"].startswith(test)]
            if not hits:
                continue
            per_round = []
            for n in sorted({r["round"] for r in hits}):
                h = [r for r in hits if r["round"] == n]
                per_round.append(1000 * sum(r[kind + "_n"] for r in h) / sum(r[kind + "_ms"] for r in h))
            mean, n = statistics.mean(per_round), len(per_round)
            s = {"mean": round(mean, 2), "rounds": n, "min": round(min(per_round), 2), "max": round(max(per_round), 2)}
            if n > 1:
                half = T95.get(n - 1, 2.262) * statistics.stdev(per_round) / math.sqrt(n)
                s["ci95_percent"] = round(100 * half / mean, 2)
            own = "engine_pp" if kind == "prompt" else "engine_tg"
            if all(own in r for r in hits):
                n_key = kind + "_n"
                s["engine_reported"] = round(sum(r[n_key] for r in hits) / sum(r[n_key] / r[own] for r in hits), 2)
            if kind == "gen" and sum(r["draft_n"] for r in hits):
                s["draft_acceptance"] = round(sum(r["draft_accepted"] for r in hits) / sum(r["draft_n"] for r in hits), 3)
            watts = [r["watts"] for r in hits if r.get("watts")]
            if watts and name in ("tg", "pp_11k"):
                s["watts"] = round(statistics.mean(watts), 1)
            out[arm][name] = s
    return out


def verdict(cfg, summary, rows, deviations, rounds_done):
    reasons = [f"non-standard: {d}" for d in deviations]
    if rounds_done < cfg["rounds"]:
        reasons.append(f"only {rounds_done} of {cfg['rounds']} rounds")
    if any(r["thinking"] for r in rows):
        reasons.append("the model was thinking; the test needs thinking off")
    for arm, metrics in summary.items():
        for name, s in metrics.items():
            own = s.get("engine_reported")
            if own and abs(s["mean"] / own - 1) * 100 > cfg["crosscheck_percent"]:
                reasons.append(f"{arm} {name}: measured {s['mean']} t/s but the engine reports {own}")
            if s.get("ci95_percent", 999) > cfg["solid_ci_percent"]:
                reasons.append(f"{arm} {name}: 95% interval is ±{s.get('ci95_percent', '?')}%, over ±{cfg['solid_ci_percent']}%")
    return {"solid": not reasons, "reasons": reasons}


def run(cfg, setup, system, gpu, args, deviations):
    os.makedirs(LOGS, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"v{cfg['test_version']}-{system['name']}-{setup['name']}-{stamp}" + ("-quick" if args.quick else "")
    raw_path = os.path.join(LOGS, base + ".jsonl")
    rows, info = [], describe(system, gpu)
    sampler = Sampler(gpu)
    sampler.start()
    rounds = 1 if args.quick else cfg["rounds"]
    managed = setup["start"] == "managed"
    done, arms = 0, list(setup["arms"]) if managed else [setup["arm"]]
    # the baseline restarts for every arm, so its prompts can be identical everywhere; a running server may remember them
    session = "000000" if managed else stamp[-6:]
    with open(raw_path, "w") as raw:
        def emit(row):
            rows.append(row)
            raw.write(json.dumps(row) + "\n")
            raw.flush()
            rate = 1000 * row["gen_n"] / max(row["gen_ms"], .001)
            pp = 1000 * row["prompt_n"] / max(row["prompt_ms"], .001)
            what = f"PP {pp:7.1f} t/s" if row["test"].startswith("prefill") else f"TG {rate:7.1f} t/s"
            print(f"  round {row['round']} {row['arm']:5} {row['test']:15} {what}", flush=True)
        # round 0 is a full warm-up: it fills the page cache and heats the machine. Recorded, never averaged.
        for rnd in range(1 if args.quick else 0, rounds + 1):
            for arm in arms if rnd % 2 == 0 else arms[::-1]:
                log = os.path.join(LOGS, f"{base}-r{rnd}-{arm}.log")
                with LlamaServer(cfg, setup, args, gpu, arm, log) if managed else ExternalServer(setup) as server:
                    measure(cfg, server, sampler, arm, rnd, emit, args.quick, session)
                time.sleep(3 if args.quick else cfg["cooldown_seconds"])
            done = rnd
    sampler.stopping.set()
    summary = summarize(cfg, arms, rows)
    result = {"test_version": cfg["test_version"], "date": stamp, "quick": args.quick,
              # the server address may be private, so it is left out
              "setup": {k: v for k, v in setup.items() if k != "url"},
              "engine_detected": engine_details(setup, args),
              "standard_weights": managed or setup["model_sha256"] == cfg["models"]["main"]["sha256"],
              "system": system, "detected": info, "test": cfg,
              "deviations": deviations, "verdict": verdict(cfg, summary, rows, deviations, done), "summary": summary, "rows": rows}
    out_dir = LOGS if args.quick else args.out
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, base + ".json")
    with open(path, "w") as f:
        json.dump(result, f, indent=1)
    print_summary(result)
    print(f"\nSaved {os.path.relpath(path)}")


def print_summary(result):
    print()
    for arm, metrics in result["summary"].items():
        for name, s in metrics.items():
            print(f"{arm:6} {name:10} {s['mean']:8.1f} t/s  ±{s.get('ci95_percent', '?')}%  ({s['min']}–{s['max']})")
    v = result["verdict"]
    print(f"\nEngine: {setup_title(result['setup'])}" + ("" if result["standard_weights"] else ", DIFFERENT MODEL FILE"))
    print(f"Standard test v{result['test_version']}: " + ("SOLID" if v["solid"] else "NOT SOLID\n  - " + "\n  - ".join(v["reasons"])))


def report(args):
    print("| Test | GPU | CUs | GB/s | Engine | Same model file | Date | PP 11K | PP 43K | TG plain | TG MTP | TG MTP at 43K | W (TG MTP) | Solid |")
    print("|---|---|---:|---:|---|---|---|---:|---:|---:|---:|---:|---:|---|")
    version = json.loads(read(os.path.join(HERE, "config.json")))["test_version"]
    results = [json.loads(read(p)) for p in glob.glob(os.path.join(args.out, "*.json"))]
    results = [r for r in results if r["test_version"] == version]
    for r in sorted(results, key=lambda r: (r["system"]["bandwidth_gbs"], r["system"]["name"], not r["setup"]["baseline"], r["date"])):
        def cell(arm, name):
            s = r["summary"].get(arm, {}).get(name)
            return f"{s['mean']:.1f} ±{s.get('ci95_percent', '?')}%" if s else "—"
        s = r["system"]
        print(f"| v{r['test_version']} | {s['gpu']} | {r['detected']['compute_units']} | {s['bandwidth_gbs']} | {setup_title(r['setup'])} | {'yes' if r['standard_weights'] else 'NO'} | {r['date'][:8]} | "
              f"{cell('plain', 'pp_11k')} | {cell('plain', 'pp_43k')} | {cell('plain', 'tg')} | {cell('mtp', 'tg')} | "
              f"{cell('mtp', 'tg_at_43k')} | {r['summary'].get('mtp', {}).get('tg', {}).get('watts', '—')} | "
              f"{'yes' if r['verdict']['solid'] else 'NO'} |")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["check", "run", "report"])
    ap.add_argument("--system", help="system file, e.g. systems/890m.json")
    ap.add_argument("--setup", default=BASELINE, help="engine setup file (default: the llama.cpp baseline)")
    ap.add_argument("--server", help="path to llama-server (llama.cpp setups)")
    ap.add_argument("--models", help="folder holding both model files (llama.cpp setups)")
    ap.add_argument("--device", help="llama.cpp device (default: the first one, such as Vulkan0)")
    ap.add_argument("--render-minor", type=int, help="with several identical GPUs: 128 for renderD128, and so on")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--quick", action="store_true", help="short check that everything works; never a result")
    ap.add_argument("--allow", action="append", default=[], metavar="NAME",
                    help="run despite this preflight problem; recorded, and the result is not solid")
    ap.add_argument("--out", default=RESULTS, help="results folder")
    args = ap.parse_args()
    if args.action == "report":
        return report(args)
    if not args.system:
        ap.error("--system is required")
    setup = load_setup(args.setup)
    if setup["start"] == "managed":
        if not (args.server and args.models):
            ap.error("--server and --models are required for this setup")
        args.server, args.device = os.path.abspath(args.server), args.device or setup["device_prefix"] + "0"
    cfg, system = json.loads(read(os.path.join(HERE, "config.json"))), json.loads(read(args.system) or "null")
    if not system:
        sys.exit(f"Cannot read {args.system}")
    print(f"RDNA standard test v{cfg['test_version']}: {args.action}{' --quick' if args.quick else ''} on {system['gpu']}")
    print(f"Engine: {setup_title(setup)}")
    gpu = Gpu(system["gfx_target"], args.render_minor)
    problems = preflight(cfg, setup, system, gpu, args)
    for name, text in problems:
        print(f"{'ALLOWED' if name in args.allow else 'PROBLEM'} [{name}] {text}")
    if [n for n, _ in problems if n not in args.allow]:
        sys.exit("\nNot ready. Fix the problems above, or pass --allow NAME to run a non-standard test.")
    print("Ready.")
    if args.action == "run":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
        try:
            run(cfg, setup, system, gpu, args, [t for _, t in problems])
        except (RuntimeError, OSError) as e:
            sys.exit(f"\nTest stopped, no result saved: {e}")


if __name__ == "__main__":
    main()
