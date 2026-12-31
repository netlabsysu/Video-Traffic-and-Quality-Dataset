# Video Traffic and Quality Dataset

This repository accompanies the following paper. When using these codes and data, please provide a reference to the article:

J. Deng, H. Shi, Y. Xie and S. Tang, "A Proactive Video Quality Perception Approach Based on Network Traffic Behavior," in IEEE Transactions on Networking, doi: 10.1109/TON.2026.3766378. 

## Research Overview

The increasing demand for high-quality video services poses significant challenges to service quality assurance under resource-constrained network conditions. Existing approaches, including network-independent video quality adaptation, application-layer information sharing, and traffic-based video quality perception, exhibit limitations in terms of performance, security, and versatility.

In this work, we propose a proactive video quality perception approach from the network perspective. A dual hidden-state model is developed to characterize the interactions between video quality and its underlying network traffic through two intertwined stochastic processes: the traffic behavior state process and the video quality state process. A dual-channel bidirectional long short-term memory (BiLSTM) network incorporating a cross-attention mechanism is employed to jointly capture contextual and interactional information for video quality estimation.

To support experimental evaluation, we develop a cross-platform data collection framework that simultaneously captures network traffic and player statistics from Bilibili, Netflix, and YouTube. **This repository provides data collection code and accompanying documentation to support further research on traffic-based video quality perception.**



## Data availability

The full dataset will be hosted separately because of its size.

**Dataset download:** We are processing approval procedures for releasing the datasets. They will be made publicly available soon.

To record your own sessions, see [Collecting new data](#collecting-new-data). The directory layout and reading example below describe the full dataset.



## Collecting new data

The [collection script](data_collection.py) uses Selenium to control the browser and read player diagnostics while TShark captures network traffic.

### Prerequisites

The collector requires a Windows desktop, Python 3.9 or later, Edge or Chrome, TShark, and Npcap. Make sure `tshark` is on your PATH and your account has permission to capture traffic.

Selenium controls Edge through `msedgedriver` and Chrome through `chromedriver`. If Selenium cannot obtain the driver automatically, download a driver compatible with your browser version and add its directory to PATH.

Install the [Python dependencies](requirements.txt) in your active environment and list the available capture interfaces.

```bash
python -m pip install -r requirements.txt
tshark -D
```

| Package | Purpose |
| --- | --- |
| `pandas` | Organize observations, process timestamps, and export CSV files |
| `selenium>=4` | Control the browser and read player state |
| `PyAutoGUI` | Automate mouse and keyboard input |

### Running the collector

Before collecting data, we recommend turning off autoplay for the next video or episode in the platform’s playback settings. This reduces the risk of recording data from the next video in the same sample.

In `main()`, edit the selected platform's `video_dict` to specify categories and video IDs. The collector stores browser profiles under `%LOCALAPPDATA%\VideoCollection`. If a service requires sign-in, use an account authorized to access the content. Keep the desktop available while the collector controls the mouse and browser.

Edit [run_collection.sh](run_collection.sh) and save your settings. Replace the example interface number in `--interface 1` with the number of your target interface from `tshark -D`.

```bash
exec python data_collection.py \
  --website YouTube \
  --browser edge \
  --interface 1 \
  --res_select false \
  --resolutions 720p \
  --store_dir "./new_captures" \
  --no_limit
```

Run the launcher from the project directory in Git Bash.

```bash
bash run_collection.sh
```

The example uses Edge to collect YouTube videos and saves the results in `new_captures/` alongside the script. With `--res_select false`, the collector leaves the current player setting unchanged and ignores `--resolutions 720p`. Set `--res_select true` to request a specific quality. To collect several quality levels in sequence, use a list such as `--resolutions 360p 720p 1080p`.

Keep the backslash at the end of each continued line with no trailing spaces. Omit it on the last line. Run `python data_collection.py --help` for the full list of options.

### Command-line options

The defaults below apply when running Python directly. The launcher passes `--no_limit` to leave the router settings unchanged.

| Option | Description |
| --- | --- |
| `--website` | Choose `Bilibili`, `YouTube` (default), or `Netflix`. |
| `--browser` | Choose `edge` (default) or `chrome`. |
| `--interface` | Required. Use an interface number or name listed by `tshark -D`. |
| `--res_select` | `false` (default) preserves the current player setting. Set to `true` to request specific quality levels on Bilibili or YouTube. |
| `--resolutions` | Only applies when quality selection is enabled. Defaults to `2160p`. Separate levels with spaces, e.g. `360p 720p 1080p`. Use `auto` to explicitly select automatic quality. Available levels depend on the video and account permissions. |
| `--store_dir` | Output directory. Python defaults to `Dataset/init`. The launcher uses `./new_captures`. |
| `--no_limit` | Leave the router settings unchanged. This flag cannot be combined with either bandwidth option below. |
| `--download_KBps MIN MAX` | Before each playback, choose a random download limit between two positive integers in KB/s, inclusive. The default range is 200 to 30720. Use equal bounds for a fixed limit. |
| `--router_restore_KBps RATE` | After each playback, restore the specified positive integer limit in KB/s. Supply the original value yourself. If omitted, the last limit remains in effect. |
| `-h`, `--help` | Show help and exit. |

**Router automation warning:** Running Python directly without `--no_limit` enables router automation even if you omit the bandwidth range. Adjust the mouse coordinates in `network_control()` to match your router's admin page before using this feature. Keep `--no_limit` if you do not need rate limiting.
