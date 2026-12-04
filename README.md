# Make a game for the z1

The z1 is a handheld console with a colour screen, two joysticks, two fire buttons and a speaker. Tell a coding agent what you want to play. You can start with one sentence, even if you have never written code.

> Clone https://github.com/raegwolf/z1-starter and read AGENTS.md. Help me make a game where I fly a paper plane through hoops. The left stick steers and a fire button gives me a boost.

If you only ask the agent to clone the starter, it will ask what you want to make. Try describing what the player does and what makes it tricky. You can change your mind as you play.

Each game lives in its own folder. For a game called `paper-plane`, the agent copies the contents of `reference/` into a new `paper-plane/` folder and builds your game there. The template stays ready for your next idea. To continue a game, tell the agent its name and what you want to change.

## Setting up

Start the chat in a desktop app on the computer where you will make your game. We recommend Claude Desktop or ChatGPT/Codex Desktop in a local coding session, with reasoning effort set to **High** where available. Give the agent access to the starter folder and a local terminal. It can then check your computer, install the tools and tell you when it is ready. You can describe your game while it gets set up.

| What you need | macOS | Windows | What it does |
| --- | --- | --- | --- |
| Desktop coding app and a writable starter folder | Required | Required | Lets the agent create files and run commands on your computer. |
| Shell | Built-in `sh` | Developer PowerShell for Visual Studio | Runs the starter commands with the local build tools available. |
| Python 3.10–3.14 with SSL, LZMA, venv and pip | Required | Required | Runs the starter tools and installs PlatformIO. |
| Xcode with its command-line tools and macOS SDK | Required | — | Provides Apple Clang and the libraries for running game checks on the Mac. |
| Microsoft Visual C++ (MSVC) Build Tools and Windows SDK | — | Required | Provides the C++ headers, libraries and linker. In Visual Studio Installer, select **Desktop development with C++** and include MSVC and the Windows SDK. |
| LLVM with `clang++` on PATH | — | Required | Compiles the starter's host checks in Developer PowerShell. |
| Internet access for setup | Required | Required | Downloads the starter and any missing build tools. |
| PlatformIO Core 6.2.0, the pinned ESP32-S3 compiler and Arduino SDK, and esptool | Installed by the starter | Installed by the starter | The first build downloads these into `tools/.pio/` and verifies the firmware image. |
| Git | For cloning | For cloning | Downloading and unpacking the starter ZIP also works. |
| FFmpeg with `libmp3lame` and ffprobe | For music conversion | For music conversion | Needed when converting sampled music as described in the hardware guide. |
| z1 with its launcher installed and a USB-C data cable | For console playtests | For console playtests | Connect these when you are ready to play on the z1. |

### How the agent checks setup

Run these checks from the starter folder **before creating or changing a game**. Install any missing tools, then repeat the check in the same local shell that will build the game.

1. **Check the native compiler.** On macOS, run `xcodebuild -version`, `xcrun --find clang++` and `xcrun --sdk macosx --show-sdk-path`. If only the standalone command-line tools are active, install or select the full Xcode app and complete its first launch. On Windows, use Developer PowerShell and run `Get-Command cl.exe, link.exe, clang++.exe` and `clang++ --version`. Install the Windows SDK and ensure the shell has loaded the Visual C++ environment.
2. **Check Python.** Run `python3 -c "import ssl, lzma, venv, ensurepip, sys; print(sys.version); assert (3, 10) <= sys.version_info < (3, 15)"` on macOS. On Windows use `py -3` or `python` with the same arguments. If the scripts select a different interpreter, set `Z1_BOOTSTRAP_PYTHON` to the compatible executable's full path.
3. **Run the reference host checks.** Use `./reference/tools/test-host.sh` on macOS or `.\reference\tools\test-host.ps1` on Windows. The reference host checks and desktop game harness both compile with C++17 on macOS and Windows.
4. **Build the reference firmware.** Use `./reference/publish.sh --build-only` on macOS or `.\reference\publish.ps1 --build-only` on Windows. This installs the pinned firmware tools on first use. Setup is ready when the host checks pass and the build prints the path to the verified `firmware.bin`. You can leave the z1 unplugged throughout setup.

## Play on your laptop

Say **“start the harness”** to play the current game on macOS or Windows. With no game selected, the harness shows a tile for each game in your starter folder. Click one to play. W/A/S/D and the arrow keys move the two sticks. Space and Return press the left and right action buttons. Escape brings back the game tiles.

After the first version, the agent offers a laptop playtest. An open harness restarts with your changes after each round of code edits. See the [harness commands and controls](harness/README.md).

## Play on your z1

After it finishes the first version, the agent will offer to put it on your z1. If you say yes, connect the **USB-to-UART** port of your z1 to your computer with a USB-C **data** cable. Let go of both sticks so the console can find their centres at startup. Tell the agent when you are connected.

The agent installs the game and the console restarts into it. Hold both fire buttons for three seconds to return to the launcher. Tell the agent what you saw or what you would like to try next.

## How games run

The game reads the controls and advances play using elapsed time while the display sends the last finished image. The starter draws into reusable buffers in PSRAM. Sending a whole frame takes at least 92 ms at 40 MHz, so a fast game can update just the parts that changed. The [hardware guide](reference/README.md#buffered-video-and-asynchronous-tft-writes) explains the display and its transfer limits.

## Commands for the agent

Run these from the checkout. Each game folder shares the tools in the root `tools/` directory. Copying the template includes its wiring guide, source, tests and local instructions.

| Operation | macOS shell | Windows PowerShell |
| --- | --- | --- |
| Create a game | `./new-game.sh paper-plane` | `.\new-game.ps1 paper-plane` |
| Open the game on the laptop | `python3 harness/run.py paper-plane` | `py -3 harness/run.py paper-plane` |
| Run host checks | `./paper-plane/tools/test-host.sh` | `.\paper-plane\tools\test-host.ps1` |
| Build without a console | `./paper-plane/publish.sh --build-only` | `.\paper-plane\publish.ps1 --build-only` |
| Preview the install on a connected z1 | `./paper-plane/publish.sh --dry-run` | `.\paper-plane\publish.ps1 --dry-run` |
| Install and boot the game | `./paper-plane/publish.sh` | `.\paper-plane\publish.ps1` |

If Windows policy blocks local PowerShell scripts, the agent can use the same Python utilities directly. For setup, run `py -3 reference/tools/test_host.py` and `py -3 tools/publish.py reference --build-only`. Once setup passes, run `py -3 tools/new_game.py paper-plane`, `py -3 paper-plane/tools/test_host.py` and `py -3 tools/publish.py paper-plane --build-only`. For an agreed playtest, omit `--build-only`.

Games share the downloaded tools in `tools/.pio/`. The game ROM is written to `<game>/.pio/build/esp32-s3-n16r8/firmware.bin`. Building and running host checks work without a z1.

Deployment requires a z1 with its launcher already installed in OTA0. OTA slots are spaces in flash where the console keeps games. The publisher updates a game with the same folder label. For a new game, it uses an empty slot or allocates a new one. If no free slot fits, it lists installed games and stops. After the player chooses a game to replace, the agent can pass its number with `--slot`. The publisher verifies the written game, sets and verifies the boot slot, then resets the console. A single connected USB serial device is detected automatically. Use `--port COM4` on Windows or the appropriate `/dev/cu.*` device on macOS when more than one port is present.

The [hardware reference](reference/README.md) covers wiring, controls, sound and drawing. The original starter code and documentation are provided under the [MIT License](LICENSE).
