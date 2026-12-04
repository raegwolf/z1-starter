# z1 laptop harness

Play a starter game in a native, resizable macOS or Windows window. The laptop builds and runs the C++ game in the selected folder. The reference template, harness, tools and hidden folders stay out of the library. A fresh starter has an empty library until you create your first game.

## Start the harness

Run from the starter root with Python and the C++ compiler in the [setup guide](../README.md#setting-up). On Windows use Developer PowerShell with LLVM and the Windows SDK available. The window uses Cocoa on macOS and Win32/GDI+ on Windows.

| Open | macOS | Windows |
| --- | --- | --- |
| Game tiles | `python3 harness/run.py` | `py -3 harness/run.py` |
| A particular game | `python3 harness/run.py paper-plane` | `py -3 harness/run.py paper-plane` |
| Restart an open harness after editing | `python3 harness/run.py --restart-if-running paper-plane` | `py -3 harness/run.py --restart-if-running paper-plane` |

Replace `paper-plane` with your game folder name. Click its tile to load it into the window. Starting another harness from the same checkout replaces the previous window. The restart command leaves a closed harness closed. Build errors appear in the terminal, and Escape returns to the tiles so you can select another game.

| Console input | Laptop input |
| --- | --- |
| Left stick up / left / down / right | W / A / S / D |
| Right stick up / left / down / right | ↑ / ← / ↓ / → |
| Left / right action | Space / Return (Enter) |
| Return to game tiles | Escape, the Games button, or hold both actions for three seconds |

Keys can be held together. Each axis supplies −100, 0 or +100 in screen coordinates and returns to neutral on release. Losing window focus releases all controls.

## Game interface

Create a game with the starter's new-game utility. The harness discovers direct child folders with both `platformio.ini` and `src/main.cpp`. It compiles `src/game/**/*.cpp` for the selected game on first play. Reopening a tile starts a fresh game. Restart the harness to rebuild edits.

The [reference Game class](../reference/src/game/game.h) owns play-session state. Both platforms construct it, call `update(left, right, elapsedMs)` with the two logical sticks and fire buttons, then call `draw(canvas, nowMs)` to render the 480 × 320 RGB666 image. Keep reusable game sources and embedded assets under `src/game/`. Firmware polls input and draws as display buffers become available. The desktop uses its own clock and presents the same image in the enclosure's screen opening.

For a game created before this interface was introduced, move its existing state, update and drawing code into the shared Game class. Call that class from the existing firmware loop as in [the reference](../reference/src/main.cpp). Keep GPIO, NVS, I2S and SPI setup in the ESP32 path. Games that use audio or persistence need a desktop implementation of those services to exercise them on the laptop. Use the console to check physical display timing, analog travel and hardware peripherals.

## Enclosure drawing

The front view uses the [v12 front STEP](https://github.com/raegwolf/z1/blob/HEAD/enclosure/v12/z1-01-front.step) in millimetres. Its 184 × 82 mm stadium has end arcs of radius 41 mm centred at X = ±51 mm and a concentric 38 mm face rim. The centred screen opening measures 78 × 53 mm. Each Ø26 mm stick opening is centred at X = ±65 mm. The game image keeps its 3:2 aspect ratio inside the opening. Rectangular north tabs mark the two action buttons at the [closed product](https://github.com/raegwolf/z1/blob/HEAD/enclosure/v12/z1-product.step) button positions. The outlines use a two-pixel stroke at every window size.
