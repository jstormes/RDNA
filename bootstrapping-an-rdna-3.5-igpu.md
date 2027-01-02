# Bootstrapping an RDNA 3.5 iGPU (AMD Strix family)

**This guide is for these iGPUs:**

| iGPU | GPU type | Chip family | Measured in the [README](README.md) |
|---|---|---|---|
| Radeon 890M | `gfx1150` | Strix Point, Gorgon Point | Yes: Ryzen AI 9 HX PRO 370, ThinkPad P14s Gen 6 |
| Radeon 880M | `gfx1150` | Strix Point, Gorgon Point | No |
| Radeon 8060S | `gfx1151` | Strix Halo | Yes: Ryzen AI Max+ 395 |
| Radeon 8050S | `gfx1151` | Strix Halo | No |
| Radeon 8065S | `gfx1151` | Gorgon Halo | No |

The Radeon 860M and 840M are also RDNA 3.5, but they are a different GPU type (`gfx1152`) that Gufo doesn't support.
For a Radeon 780M, 760M or 740M, use [the RDNA 3 guide](bootstrapping-an-rdna-3-igpu.md).

These steps are for Ubuntu 26.04 and [Gufo](https://github.com/gufo-org/gufo) 0.46.0. Copy a whole block,
paste it into a terminal and press Enter.

## 1. Check that your iGPU works with Gufo

Gufo supports two GPU types, `gfx1150` and `gfx1151`. They cover the iGPUs listed above.

This block checks your GPU, memory and free disk space. It changes nothing and needs no extra software.

```bash
(
v=$(awk '$1 == "gfx_target_version" && $2 > 0 {print $2}' /sys/class/kfd/kfd/topology/nodes/*/properties 2>/dev/null | xargs)
case " $v " in
  *" 110500 "*) echo "GPU:    OK, gfx1150 (Strix Point family)" ;;
  *" 110501 "*) echo "GPU:    OK, gfx1151 (Strix Halo family)" ;;
  "  ") echo "GPU:    NOT FOUND. No AMD GPU is available to compute software." ;;
  *) echo "GPU:    NOT SUPPORTED by Gufo (found version $v, needs 110500 or 110501)" ;;
esac
m=$(awk '/^MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)
[ "$m" -ge 56 ] && echo "Memory: OK, $m GiB usable" || echo "Memory: LOW, $m GiB usable. This guide assumes 64 GB installed."
d=$(df --output=avail -B1000000000 "$HOME" | tail -1 | xargs)
[ "$d" -ge 50 ] && echo "Disk:   OK, $d GB free" || echo "Disk:   LOW, $d GB free. The model needs 38 GB, plus room to work."
)
```

Continue if all three lines say `OK`. If not:

- **GPU not supported:** the official Gufo doesn't run on other AMD graphics. For a Radeon 780M, use
  [the RDNA 3 guide](bootstrapping-an-rdna-3-igpu.md).
- **GPU not found:** this needs Ubuntu running directly on the computer, not in a virtual machine or WSL.
- **Memory low on a 64 GB computer:** the BIOS may be setting memory aside for graphics. Set **UMA Frame Buffer
  Size** (the name varies) to the smallest choice. Gufo uses ordinary memory instead.

## 2. Set up memory and GPU access, then restart

Gufo needs to use more memory than Ubuntu lets the iGPU have by default. This block:

- lets the iGPU use up to 85% of memory (it only takes what it needs)
- gives your user access to the GPU, and lets Gufo keep the model in memory

```bash
(
m=$(awk '/^MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)
[ "$m" -ge 56 ] || { echo "STOPPED: only $m GiB of memory is usable. See step 1."; exit 1; }
mib=$((m * 85 / 100 * 1024)); pages=$((mib * 256))
sudo usermod -aG render,video "$USER" &&
sudo mkdir -p /etc/systemd/system/user@.service.d /etc/default/grub.d &&
printf '[Service]\nLimitMEMLOCK=infinity\n' | sudo tee /etc/systemd/system/user@.service.d/memlock.conf >/dev/null &&
echo "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT amdgpu.gttsize=$mib ttm.pages_limit=$pages ttm.page_pool_size=$pages\"" |
  sudo tee /etc/default/grub.d/90-gufo.cfg >/dev/null &&
sudo update-grub &&
echo "DONE. Restart the computer now, then continue with step 3." || echo "FAILED. Nothing will change until this works."
)
```

**Restart the computer before you continue.** To undo the memory setting later, delete
`/etc/default/grub.d/90-gufo.cfg`, run `sudo update-grub` and restart.

## 3. Install Gufo

This downloads Gufo 0.46.0 (265 MB) and installs it in `/opt`. If the connection drops, it tries again and continues where
it stopped.

```bash
(
D=/opt/gufo-v0.46.0-linux-x86_64; F=gufo-v0.46.0-linux-x86_64.tar.gz
trap 'echo "Stopped. Paste this again to continue."; exit 130' INT
grep -q amdgpu.gttsize /proc/cmdline || { echo "STOPPED: do step 2 and restart first."; exit 1; }
mkdir -p ~/Downloads && cd ~/Downloads || exit 1
get() {  # get NAME SHA256 URL
  [ -f "$1" ] && { echo "Already downloaded: $1"; return 0; }
  bad=0
  for try in $(seq 1 100); do
    echo "Downloading $1 (try $try)"
    wget -c -q --show-progress --tries=1 --timeout=60 -O "$1.part" "$3"; code=$?
    [ $code = 3 ] && { echo "Cannot write to $PWD. Is the disk full?"; return 1; }
    if [ $code = 0 ]; then
      echo "Checking $1"
      echo "$2  $1.part" | sha256sum -c --quiet && { mv "$1.part" "$1"; return 0; }
      rm -f "$1.part"; bad=$((bad + 1))
      [ $bad = 2 ] && { echo "$1 failed its checksum twice."; return 1; }
    fi
    sleep 15
  done
  return 1
}
get "$F" \
  3f4296f9cab75105384429d2b5bbe502c6d1183ab3a24a60e9517c10809bfe62 \
  "https://github.com/gufo-org/gufo/releases/download/v0.46.0/$F" &&
sudo tar xzf "$F" --no-same-owner -C /opt && sudo ln -sfn "$D" /opt/gufo ||
  { echo "NOT FINISHED. Paste this again to continue."; exit 1; }
echo "GUFO IS INSTALLED"
)
```

## 4. Download the Q4 model

Gufo downloads the model itself: 37.8 GB into `~/.local/share/gufo/models`. You get
[Unsloth's UD-Q4_K_XL](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) of Qwen4-35B-A3B, an image projector so it
can read pictures, and a DFlash2 draft model that speeds up generation. Each
Gufo release fetches the exact version it was built for.

Gufo checks every file. If the connection drops, this block tries again and continues where it stopped. You can also
press Ctrl+C and paste it again later.

```bash
(
G=/opt/gufo/bin/gufo; quick=0
trap 'echo "Stopped. Paste this again to continue."; exit 130' INT
[ -x "$G" ] || { echo "STOPPED: install Gufo first."; exit 1; }
for try in $(seq 1 100); do
  echo "Downloading the model (try $try)"; began=$SECONDS
  "$G" model install qwen4-35b-a3b-q4 && { echo "THE MODEL IS READY"; exit 0; }
  # A lost connection takes Gufo a while to report. Quick failures are something else, such as a full disk.
  [ $((SECONDS - began)) -lt 10 ] && quick=$((quick + 1)) || quick=0
  [ $quick = 3 ] && break
  sleep 15
done
echo "NOT FINISHED. Fix the error shown above, then paste this again."
)
```

It is done when the last line says `THE MODEL IS READY`.

## 5. Start Gufo

This starts Gufo with the Q4 model, now and every time you log in.

```bash
(
G=/opt/gufo/bin/gufo
grep -q amdgpu.gttsize /proc/cmdline || { echo "STOPPED: do step 2 and restart first."; exit 1; }
"$G" model list | grep -qE '^ *qwen4-35b-a3b-q4 .* installed ' || { echo "STOPPED: download the model first."; exit 1; }
mkdir -p ~/.config/systemd/user
cache=8589934592; [ "$(awk '/^MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)" -ge 80 ] || cache=2147483648
cat > ~/.config/systemd/user/gufo.service <<EOF
[Unit]
Description=Gufo: Qwen4-35B-A3B-UD-Q4_K_XL on 127.0.0.1:8080

[Service]
ExecStart=/opt/gufo/bin/gufo serve llm --host 127.0.0.1 --port 8080 --no-download \\
  --served-model-name Qwen4-35B-A3B-UD-Q4_K_XL \\
  --model qwen4-35b-a3b-q4 --speculative dflash2 \\
  --context 131072 --sessions 1 --cache-ram-bytes $cache
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload && systemctl --user enable gufo && systemctl --user restart gufo || exit 1
echo "Loading the model. This can take a few minutes."
for i in $(seq 300); do
  wget -q --tries=1 --timeout=2 -O - http://127.0.0.1:8080/v1/models 2>/dev/null | grep -q Qwen4-35B-A3B-UD-Q4_K_XL &&
    { echo "GUFO IS READY"; exit 0; }
  sleep 1
done
echo "Gufo did not start. Its last messages:"; journalctl --user -u gufo -n 20 --no-pager
)
```

Gufo only accepts connections from this computer. To free the memory, run `systemctl --user stop gufo`; to load the
model again, run `systemctl --user start gufo`.

## 6. Install pi

[pi](https://pi.dev) is a coding agent for the terminal. This block installs Node.js 22.24.0, which pi needs, then
runs pi's official installer and connects pi to Gufo. If you already have pi or your own pi settings, it leaves them
alone.

```bash
{ (
trap 'echo "Stopped. Paste this again to continue."; exit 130' INT
fail() { echo "NOT FINISHED. Paste this again to continue."; exit 1; }
N=node-v22.24.0-linux-x64; B=~/.local/share/pi-node; A=~/.pi/agent
mkdir -p ~/Downloads ~/.local/bin "$B" "$A" && cd ~/Downloads || fail
get() {  # get NAME SHA256 URL
  [ -f "$1" ] && { echo "Already downloaded: $1"; return 0; }
  bad=0
  for try in $(seq 1 100); do
    echo "Downloading $1 (try $try)"
    wget -c -q --show-progress --tries=1 --timeout=60 -O "$1.part" "$3"; code=$?
    [ $code = 3 ] && { echo "Cannot write to $PWD. Is the disk full?"; return 1; }
    if [ $code = 0 ]; then
      echo "Checking $1"
      echo "$2  $1.part" | sha256sum -c --quiet && { mv "$1.part" "$1"; return 0; }
      rm -f "$1.part"; bad=$((bad + 1))
      [ $bad = 2 ] && { echo "$1 failed its checksum twice."; return 1; }
    fi
    sleep 15
  done
  return 1
}
command -v curl >/dev/null || { sudo apt-get update && sudo apt-get -o Acquire::Retries=5 install -y curl; } || fail
if [ ! -x "$B/current/bin/node" ]; then
  get "$N.tar.xz" \
    d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2 \
    "https://nodejs.org/dist/v22.24.0/$N.tar.xz" &&
  tar xJf "$N.tar.xz" -C "$B" && ln -sfn "$B/$N" "$B/current" || fail
fi
export PATH="$HOME/.local/bin:$B/current/bin:$PATH"
if [ ! -s "$A/install/current-version" ]; then
  for try in 1 2 3 4 5; do
    echo "Installing pi (try $try)"
    wget -q --timeout=60 -O pi-install.sh https://pi.dev/install.sh && setsid -w sh pi-install.sh </dev/null && break
    sleep 15
  done
fi
pi --version || fail
[ -e "$A/models.json" ] && echo "Keeping your own $A/models.json" || cat > "$A/models.json" <<'EOF'
{
  "providers": {
    "gufo": {
      "baseUrl": "http://127.0.0.1:8080/v1",
      "api": "openai-completions",
      "apiKey": "local",
      "compat": {
        "supportsStore": false,
        "supportsDeveloperRole": false,
        "supportsReasoningEffort": false,
        "supportsUsageInStreaming": true,
        "supportsStrictMode": false,
        "maxTokensField": "max_tokens",
        "thinkingFormat": "chat-template",
        "chatTemplateKwargs": {
          "enable_thinking": { "$var": "thinking.enabled" },
          "reasoning_effort": { "$var": "thinking.effort" },
          "preserve_thinking": true
        }
      },
      "models": [
        {
          "id": "Qwen4-35B-A3B-UD-Q4_K_XL",
          "name": "Qwen4-35B-A3B-UD-Q4_K_XL (Gufo)",
          "reasoning": true,
          "thinkingLevelMap": { "minimal": null, "medium": null, "xhigh": "xhigh" },
          "input": [
            "text",
            "image"
          ],
          "contextWindow": 131072,
          "maxTokens": 32768,
          "cost": {
            "input": 0,
            "output": 0,
            "cacheRead": 0,
            "cacheWrite": 0
          }
        }
      ]
    }
  }
}
EOF
[ -e "$A/settings.json" ] && echo "Keeping your own $A/settings.json" || cat > "$A/settings.json" <<'EOF'
{
  "defaultProvider": "gufo",
  "defaultModel": "Qwen4-35B-A3B-UD-Q4_K_XL"
}
EOF
echo "PI IS READY"
) && export PATH="$HOME/.local/bin:$PATH"; }
```

Then check that pi, Gufo and the model work together. The answer should be `heron`:

```bash
mkdir -p ~/pi-test && cd ~/pi-test && echo 'the magic word is heron' > note.txt
pi -p "Read note.txt and tell me the magic word only."
```

To choose how much the model thinks, type `/thinking` in pi and pick `off`, `low`, `high` (the default) or `xhigh`.
Less thinking usually gives quicker answers, and more can help with hard problems. Choose before you start a
conversation: changing it partway makes Gufo read the whole conversation again.

To use it, go to a project folder and run `pi`. It works in this terminal right away. If another terminal says
`pi: command not found`, log out and back in.

## 7. Add skills to pi (optional)

Skills teach pi how to do particular jobs. This adds four from [jstormes/skills](https://github.com/jstormes/skills):

| Skill | What it does |
|---|---|
| `sudo` | Lets pi run administrator commands. You approve changes in a password window on your desktop. |
| `sudo-skip` | Stops the password window for one command that you choose |
| `docker-rootless` | Installs Docker without administrator access |
| `systemd-user-services` | Sets up programs that run in the background |

**Read this first:** the `sudo` skill needs a one-time change to your computer, which this block makes. A list of
commands that mostly only read information, such as `journalctl` and `lsblk`, will run as administrator **without a
password**, for any program running under your account. Everything else still asks.
[More about this](https://github.com/jstormes/skills#read-this-before-installing-sudo).

```bash
(
trap 'echo "Stopped. Paste this again to continue."; exit 130' INT
fail() { echo "NOT FINISHED. Paste this again to continue."; exit 1; }
export PATH="$HOME/.local/bin:$PATH"
S=~/.pi/agent/git/github.com/jstormes/skills/plugins/sudo/skills/sudo
command -v pi >/dev/null || { echo "STOPPED: install pi first."; exit 1; }
sudo apt-get update && sudo apt-get -o Acquire::Retries=5 install -y git zenity || fail
for try in 1 2 3 4 5; do
  echo "Installing the skills (try $try)"
  pi install git:github.com/jstormes/skills </dev/null && [ -f "$S/SKILL.md" ] && break
  sleep 15
done
[ -f "$S/SKILL.md" ] || fail
T=$(mktemp) && sed "s/__CLAUDE_USER__/$USER/g" "$S/assets/claude-code.sudoers.template" > "$T" &&
visudo -c -f "$T" &&
sudo install -m 0755 -o root -g root "$S/scripts/claude-askpass" /usr/local/bin/claude-askpass &&
sudo install -m 0440 -o root -g root "$T" /etc/sudoers.d/claude-code; ok=$?
rm -f "$T"; [ $ok = 0 ] || fail
echo "THE SKILLS ARE READY"
)
```

Close pi if it is open, then start it again and try the line below. It shouldn't ask for a password:

```text
/skill:sudo show me the last 5 system log errors
```

The skills were written for Claude Code, so the password window may mention Claude. Run `pi config` to turn off skills
you don't want. To undo the administrator change, run `sudo rm /etc/sudoers.d/claude-code`.
