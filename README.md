# Daniel for macOS

> [!WARNING]
> **Turn off [High precision mouse](#turn-off-high-precision-mouse) in osu!'s settings (Input > Mouse), or you can't click Daniel while osu! is in front.**

A real-time rice difficulty calculator for 4k osu!mania that runs next to osu!lazer on macOS. It shows the estimated dan, the main skillsets and a strain graph of the selected map, and follows your mods.

This is a macOS port of [Daniel](https://github.com/TheBagelOfMan/Daniel) by TheBagelOfMan, who made the app and its difficulty algorithm. For Windows and Linux, use the original.

## Requirements
- macOS with osu!lazer (tested on an Apple Silicon Mac with macOS 27). [tosu](https://tosu.app) isn't needed.
- The Xcode command line tools, to build it: `xcode-select --install`

## Install
There is no ready-made download yet, so build it once:

```bash
git clone https://github.com/avnerprojects/daniel-macos.git
cd daniel-macos
./build_macos.sh
```

This makes `dist/Daniel.app`, which you can move to your Applications folder. Open Daniel first, then click its window to open osu!.

## Usage
Tab cycles through 3 views (compact, statistics, graph) and L toggles LN on or off.
Dans run from 4th to Kappa with tiers of Low, Mid and High. Red lines on the graph are pauses.
DT, HT, and lazer custom rates are all supported.

The window can be resized, and each view keeps its own size until Daniel is closed.

Daniel stays on top of osu! in full screen too. macOS only allows that for apps without a Dock icon, so Daniel has none: closing its window (or Cmd+Q) quits it.

### Turn off high precision mouse
In osu!, go to Settings > Input > Mouse and turn off **High precision mouse**. While it is on, osu! keeps the mouse to itself as long as it is in front, so clicking Daniel on top of it only clicks osu!, for example during a replay. osu! itself recommends keeping it off on macOS. osu!'s cursor sensitivity only applies while it is on, so the cursor may move at a different speed.

If you would rather leave it on, use the shortcut below.

### Switching between osu! and Daniel
Press Control+Option+D while osu! is running to go to Daniel, even if it is minimised or hidden, and again to go back to osu!. To change it, open the settings, click the keys next to "Switch to Daniel" and press the new ones: a function key, or any key together with Control, Option or Command. Delete turns the shortcut off and Escape cancels.

### Settings
Click the gear, or press S, to open the settings. Daniel can hide itself while you play a map, spectate or watch a replay (autoplay counts as a replay), each with its own switch. It comes back at the results screen or when you leave. These are off to begin with.

It also goes away while you are using another app or desktop, or have osu! minimised, and comes back when you return to osu!. Turn "Using another app" off to keep it on screen everywhere, for example to stream it.

"Open Daniel when osu! opens" starts Daniel by itself each time osu! starts, a few seconds later, with mods detected. It adds a small launch agent to `~/Library/LaunchAgents`, which you can also see in System Settings under Login Items. Turning the setting off removes it again, so do that before deleting Daniel.

### Mods
Either turn on "Open Daniel when osu! opens" in the settings, or open Daniel first, then click its window or press O to open osu!. Mods, including custom rates, are then picked up as you change them, and the rate is shown in yellow whenever it isn't 1x.

This uses a local feed osu!lazer has for overlays and other tools. It can only be turned on as osu! starts, which is why osu! has to be opened from Daniel, or in any way that sets `OSU_WEBSOCKET_SERVER=1`. The setting does that for you. If osu! was opened normally, Daniel says so in its title and the rate can be set by hand instead. Click Daniel's window first, then:

| Key | Rate |
|---|---|
| D | DT (1.5x) on or off |
| H | HT (0.75x) on or off |
| Up / Down | 0.05x faster or slower, from 0.5x to 2x |
| 0 | back to 1x |

## How it works
As of v2.0 the difficulty algorithm is [XDC1](https://github.com/TheBagelOfMan/xdc1) which is an algorithm built from the ground up for 4K osu!mania.
XDC1 computes an overall difficulty, a strain against time graph and 7 unique skillsets (of which it shows the most relevant ones). It works by accurately modelling the different tapping techniques a player may use per hand such as using fingers, wrists or jittering and then adds hold and stamina strain on top. 
The graph displayed on Daniel is the strain without the stamina included.
The calculation happens when the map is selected so there should be little impact on performance.

### On macOS
macOS doesn't let other programs read osu!'s memory, so Daniel follows the log osu!lazer writes as it runs (`~/Library/Application Support/osu/logs`). It has every map change and every start, pause and seek during play, which gives the map, the song position and pauses. The position only moves while playing or watching a replay, not for the song select preview. Mods come from osu!'s local feed (see above). Daniel only reads osu!'s files and never changes them.

The first launch indexes your beatmaps, which takes a few seconds. The index is kept in `~/Library/Caches/Daniel`. If osu!'s folder isn't found, set `DANIEL_OSU_DIR` to it.

## Accuracy
This section is from the original Daniel, by TheBagelOfMan. The port uses the same algorithm.

Daniel is now tested on LeoBlackMT's [VSRG Dan Estimation Benchmark](https://benchmark.leoblack.top) which compares an algorithm's rating with the labelled dan of each map. MAE (mean absolute error) is the average distance from the labelled dan so 0.17 means that Daniel is off by around a sixth of a dan on average. Note that on the site Daniel (v1) was not fitted to the scale properly and its actual results (excluding marathon courses) are below. On the site v2 is XDC1.

Daniel is built primarily for 4K rice from Alpha to Theta so the set I've measured them on is: rice maps with a labelled dan of 10.5 to 18.5 (11 to 19 in Daniel's scale) excluding marathon courses.

| 4K rice, Alpha to Theta (10.5 to 18.5), excluding marathon courses | Daniel v1 | Daniel v2 (XDC1) |
|---|---|---|
| MAE | 0.230 | **0.174** |
| Within 0.2 of the labelled dan | 58% | **68%** |
| Within half a dan | 90% | **95%** |
| Within a full dan | 98% | **99.6%** |

Both versions were scored on the same 1,115 maps. XDC1's official result on this set is 0.173 MAE and 0.180 across all rated rice maps. As of November 2026 it is the lowest rice MAE on the benchmark by a decent margin.

### Please note
- Marathon dan courses are overrated due to the stamina model. Daniel is intended for individual maps and not courses.
- Long notes are deliberately not fitted to the benchmark's LN scale as I believe other algorithms tend to rate LNs too high.

## Building from source
### macOS
Needs the Xcode command line tools (`xcode-select --install`).

```bash
./build_macos.sh
```
This builds XDC1 then packages Daniel into `dist/Daniel.app`. It uses your Python if it has Tk 8.6 or newer (or the one in `DANIEL_PYTHON`), and otherwise downloads one into `.macos-python`.

### Windows
The Windows and Linux code is still here, but this port isn't tested on either.

Needs Python 3 and the [Visual Studio 2022 Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) (C++ workload).

```bat
build_windows.bat
```
This builds XDC1 then packages Daniel into `dist\Daniel.exe`.

### XDC1
The difficulty algorithm XDC1 is a C++ program in `xdc1/`. On Windows, `build_xdc1.bat` builds `src/xdc1.exe` with MSVC 2022. On Linux, `build_linux.sh` builds `src/xdc1` with g++, and on macOS `build_macos.sh` builds it with clang. Set `XDC1_BIN_PATH` to use a binary from somewhere else if needed.

### Linux build
Use `build_linux.sh` to create a Linux binary:

```bash
./build_linux.sh
```

This installs dependencies in a Python venv and outputs `dist/Daniel-linux`. If g++ is missing, set `XDC1_BIN_PATH` at runtime to a Linux-compatible `xdc1` executable. On Linux/macOS it will use Wine if only `src/xdc1.exe` is available.

The Linux build of v2.0 hasn't been tested yet.

## Credits
- TheBagelOfMan, for [Daniel](https://github.com/TheBagelOfMan/Daniel) and [XDC1](https://github.com/TheBagelOfMan/xdc1)
- [tosu](https://tosu.app) (KotRik, Cherry)
- LeoBlackMT, for [VSRG Dan Estimation Benchmark](https://github.com/LeoBlackMT/VSRG-DanEstimation-Benchmark) and the osu! memory reading approach from [osumania map analyser](https://github.com/LeoBlackMT/osumania_map_analyser)

## License

[MIT](LICENSE)
