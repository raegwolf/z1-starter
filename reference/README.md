# z1 reference app

This folder contains the hardware guide and working firmware copied into each new z1 game. See the [starter README](../README.md) to begin.

## Hardware

| Component | Notes |
| --- | --- |
| ESP32-S3 N16R8 development board | Dual-core 240 MHz; 16 MB flash, 8 MB OPI PSRAM; USB-to-UART connection for programming/serial |
| 3.5-inch ILI9488 SPI TFT | 480×320 landscape; photographed module marked `3.5" TFT SPI 480X320 V1.0`; 18-bit SPI pixel interface |
| MAX98357A I2S mono amplifier | Regulated 5 V supply; no MCLK needed |
| 2 x Dual-axis analogue PS2-style joystick modules | VRX/VRY potentiometers powered from 3.3 V; centre-click unused |
| 2 x Fire switches | Active low to common ground; software reads switch state |

## Pinout

All numbers are **ESP32-S3 GPIO numbers**, not header positions. Firmware pin
assignments live in [platformio.ini](platformio.ini).

The [z1 board wiring diagram](assets/z1-esp32-s3-wiring.svg) shows every header
pin with the supplied board image rotated 180 degrees: USB ports at the top
and antenna at the bottom. It includes module-side signal names, shared power/ground
connections and unused z1 pins. The board is redrawn as editable vectors; this
is a wiring reference, not a dimensioned drawing. TFT VCC/LED voltage remains
unspecified: retain the working module's power arrangement.

### TFT display

| TFT signal | ESP32-S3 connection |
| --- | --- |
| SDI / MOSI | GPIO17 |
| SCK | GPIO16 |
| CS | GPIO3 |
| DC / RS | GPIO18 |
| RESET | GPIO8 |
| GND | Common ground |
| VCC and LED | Keep the working module's power arrangement |


### MAX98357A amplifier

| MAX98357A connection | ESP32-S3 / speaker connection |
| --- | --- |
| VIN | Regulated 5 V supply |
| GND | Common ground with ESP32-S3 |
| BCLK (supplied as “bcl k”) | GPIO40 |
| LRC / LRCLK / WS (supplied as “rc”) | GPIO41 |
| DIN | GPIO39 |
| SD / EN | 3V3 (enabled, left channel) |


### Joysticks and fire

| Component pin | ESP32-S3 connection |
| --- | --- |
| Left joystick VRX | GPIO1 |
| Left joystick VRY | GPIO2 |
| Right joystick VRX | GPIO4 |
| Right joystick VRY | GPIO5 |
| Left fire | GPIO20 or GPIO21 |
| Right fire | GPIO13 or GPIO12 |
| Both joystick VCC | 3V3 |
| Both joystick GND | Common ground with ESP32-S3 |

GPIO20 is also native USB D+. **Use the board's USB-to-UART port** with native
USB disabled, as configured in `platformio.ini`.

Connect each fire switch between one of its side's GPIOs and common ground.
The launcher diagnostic monitors both
alternatives on each side simultaneously; leave the unused pin unconnected.
The reference starter also monitors both alternatives on each side. Existing
games require matching firmware pin configuration as well.

## Screen and joystick orientation

The TFT uses **rotation 3**, 480×320 landscape, a 180-degree correction from the
original rotation 1. The equivalent ILI9488 MADCTL value is `0xE8`
(`BGR | MV | MX | MY`), with inversion off (`IPS=false`). The requested SPI
clock is 40 MHz, mode 0. The driver may quantize the requested clock.
Screen coordinates start at the top-left, with X right and Y down.

Both installed joysticks independently map calibrated physical axes as:

```text
screen X =  VRY
screen Y = -VRX
```

| Physical movement | ADC change relative to measured centre | Display direction |
| --- | --- | --- |
| Right | VRY increases (left GPIO2 / right GPIO5) | Right, positive screen X |
| Left | VRY decreases (left GPIO2 / right GPIO5) | Left, negative screen X |
| Down | VRX decreases (left GPIO1 / right GPIO4) | Down, positive screen Y |
| Up | VRX increases (left GPIO1 / right GPIO4) | Up, negative screen Y |

Display rotation and joystick rotation are separate transforms. Keep ADC
calibration/filtering in physical VRX/VRY order and apply the screen mapping
only afterward. [controls.h](src/controls.h) makes the mapping explicit for
both sticks.

Leave both sticks released at boot. Startup averages 32 samples spaced 2 ms
apart, then stores a bias per axis. ADC reads are 12-bit with 11 dB attenuation.
[joystick_axis.h](src/joystick_axis.h) applies a 240-count dead zone and a
3:1 previous/new smoothing filter, normalizing each side against its own
remaining travel to ADC 0 or 4095. Output is −100 to +100 per axis; diagonals
retain both components. Inputs are polled about every 10 ms independently of
full-frame transfer completion. Fire is active low with `INPUT_PULLUP`; add
edge detection/debouncing if a game needs one action per press.

## Buffered video and asynchronous TFT writes

**Draw every game pixel into a video buffer, then send completed frames in
asynchronous blocks.** Never clear the TFT and draw individual objects directly
onto it each frame: players would see the intermediate erase/redraw stages.

The starter demonstrates this in the [game renderer](src/game/game.cpp), [firmware loop](src/main.cpp),
[video.h](src/video.h) and [async_tft.cpp](src/async_tft.cpp):

1. Two 480×320 **RGB666** framebuffers in PSRAM use 460,800 bytes each
   (921,600 bytes total). Each allocation is 64-byte aligned. `Rgb666Canvas`
   draws packed R/G/B bytes with six significant high bits per channel directly
   into the back buffer, including background clears.
2. `presentRgb666()` keeps the completed front buffer immutable and queues
   **all fifteen SPI DMA transactions** before returning: fourteen × 32,768
   bytes and a final 2,048 bytes. Each descriptor points directly into that
   PSRAM buffer; there is no frame copy, pixel conversion or internal bounce
   buffer. The SPI interrupt handler advances the queued transfers.
3. Game code renders the other buffer while DMA runs and continues polling
   input. `poll()` drains completion results without waiting or refilling pixels.
   The old front buffer becomes writable only after the final completion. If
   rendering outruns SPI, the next completed frame waits.
4. The first full RGB666 frame initializes panel memory. The display remains
   blank until all its transfers complete; no separate black clear is needed.

The starter uses the same shared driver and pinned **Arduino 3.3.12 /
ESP-IDF 5.5.5** platform as Mario, with `Z1_TFT_PSRAM_DMA=1` and
`Z1_TFT_DIRECT_MAX_BYTES=460800`. Publishing reuses PlatformIO packages from
the shared repository `tools/.pio/pio-core` cache. The reference
requests a 40 MHz SPI clock.

SPI2 belongs exclusively to this driver. Only the Arduino loop task accesses
it; CS stays low across a frame and DC stays high during queued pixel data.
Small initialization/address commands are synchronous, issued only with the
DMA queue drained. Pixel transfers use `spi_device_queue_trans()`; the SDK
writes back CPU cache data before DMA reads PSRAM, and
`SPI_TRANS_DMA_BUFFER_ALIGN_MANUAL` rejects silent bounce copies.

This prevents application erase/redraw flicker. It does **not** guarantee
tear-free panel scanout: no tearing-effect/VSYNC connection is assigned.
At 40 MHz, a full 460,800-byte wire frame has an ideal transfer floor of about
92.16 ms (10.85 fps maximum before scheduling, clock rounding and other
overhead). Start with this clear full-frame example; higher frame rates require
measured optimizations such as dirty rectangles or smaller update areas. DMA
lets the CPU do other work; it does not increase SPI bandwidth.

### Native indexed regions

The shared driver also exposes `clearRgb666(color)` and
`presentIndexed(source, rgb666Palette, stride, x, y, width, height)` for games with indexed graphics. Call `clearRgb666()` and let it complete
before the first partial update, so untouched panel memory is initialized. A
region's width must be divisible by four to preserve DMA word alignment; its
source pointer starts at the region's top-left, while `stride` describes the
source image row width. The palette holds 64 RGB666 colours as three bytes each.

Keep source pixels and the palette immutable until `busy()` becomes false.
One task must own **all** calls to a driver instance, including initialization;
the starter uses its loop task, while Mario uses a dedicated display task.
Region transfers retain the same asynchronous staging-buffer ownership rules.
They save bandwidth only when fewer pixels change; they cannot guarantee a
particular frame rate for full-screen changes.

When reusing a completed SPI descriptor for a different-sized region, reset
`rxlength` as well as setting `length`: ESP-IDF fills a zero receive length from
the send length, even when no receive buffer is supplied. Retaining that value
can reject a shorter transfer and abort. This caused Mario's startup reboot on
the board; the driver and host regression now cover this reuse (2026-10-17).

### Screen-ready regions

`clearRgb666(color)` fills the panel using a native `video::Rgb666` colour
(black by default), including startup borders.
The fill is asynchronous and must complete before a first
partial-region update. Solid fills use temporary internal DMA staging buffers.

`presentRgb666(source, x, y, width, height)` submits one tightly packed region
asynchronously. The source contains R/G/B bytes with six significant high bits
per channel, uses exactly `width * height * 3` bytes and has no row padding.
Keep it immutable until `busy()` becomes false; width must be divisible by four.
Mario uses this API for its two 256×240 viewports. Panel bounds and task ownership
are the same as for indexed regions.

This path performs no palette lookup or colour conversion. Both the reference
starter and Mario enable **`Z1_TFT_PSRAM_DMA=1`** on ESP-IDF 5.5.5. This path
requires a 64-byte-aligned PSRAM source and byte length divisible by 64, and
rejects silent bounce copies. The starter allows up to 460,800 bytes per
submission; Mario sets `Z1_TFT_DIRECT_MAX_BYTES=184320` for its viewport.

The S3 hardware limits an ordinary SPI transaction to 32,768 bytes. The driver
queues every source range in the initial call, then drains completion results
without copying or refilling pixels. A full reference frame uses fifteen
transactions; Mario's viewport uses six. CS remains low until all complete.
A full-panel submission may be the first frame; partial regions require a
completed `clearRgb666()` or full frame first so untouched panel memory is initialized.

For apps that leave `Z1_TFT_PSRAM_DMA` disabled, the same API copies bytes into
two internal DMA staging buffers from the submitted frame.
Indexed regions and solid fills also use these two 11,520-byte staging buffers;
in direct mode they are allocated only when needed and freed on completion.
Host checks exercise staged transfers and both direct transfer capacities.

### Panel initialization

[ili9488.h](src/ili9488.h) defines commands and bit fields directly from the
[ILI Technology ILI9488 datasheet, version 100](https://files.waveshare.com/upload/2/2d/ILI9488_Data_Sheet.pdf).
The local driver pulses reset for 10 ms, waits 120 ms after release, exits sleep,
and allows another 120 ms before setting internal GRAM operation, RGB666 pixel
format, orientation and normal display mode. Section/page references accompany
the constants. The panel stays blank until the first complete frame arrives.

Initialization uses controller/supplier defaults for gamma, power voltages and
panel tuning. It contains no copied display-library initialization table or
undocumented register writes. These defaults have **not been checked on the
installed module**; brightness, gamma and stable startup need hardware validation.
If the module needs tuning, obtain its panel specifications and document the
settings here rather than importing an unrelated initialization table.

## Shared master volume

Every game with audio must read the launcher's **`z1_volume`** preference from
the **`z1` NVS namespace** at startup. It is an **unsigned byte from 0 to 10**:
**0 means muted**, **10 means full volume**, and intermediate levels apply a
linear gain of `level / 10` to the final mixed PCM samples before I2S output.
Default to **10** when the namespace/key is absent; clamp out-of-range values
to 10. Read with `Preferences::getUChar`, matching the launcher's `putUChar`.

[main.cpp](src/main.cpp) demonstrates loading the setting read-only, including
first boot before preferences exist. [audio_volume.h](src/audio_volume.h)
provides `z1_audio::scaleSample(sample, volume)` for signed 16-bit PCM, with
32-bit multiplication to avoid overflow. This starter has no decoder or track;
when adding audio, apply this helper after mixing, to every output sample.
For another sample format, apply the same gain with an appropriately wide
intermediate. Keep servicing the audio stream with zero samples at level 0.

A game's temporary mute control should output silence independently of this
master level. Unmuting restores the saved level; it must not overwrite
`z1_volume` or make a master level of 0 audible. The launcher saves changes
when either fire applies the volume slider; subsequently launched games read
the updated value. Existing game ports must implement this contract in their
own final audio-output path; documenting it does not establish that they do.

## Waveform music: 64 kbps mono

For sampled/waveform music, **recommend 64 kbps constant-bitrate mono MP3**.
Convert WAV or MP3 source assets offline, retaining the original master. This
is the compressed file bitrate (64,000 bits/s, roughly 8 KB/s), not the sample
rate, PCM playback bitrate or I2S bit clock. Prefer the WAV master when available
to avoid an additional lossy MP3 generation.

Install FFmpeg with its `libmp3lame` encoder. From the directory containing your
source, either command produces a 24 kHz, mono, 64 kbps MP3 (the output name
must differ from the input):

```sh
ffmpeg -n -i "music.wav" -map 0:a:0 -vn -ac 1 -ar 24000 -c:a libmp3lame -b:a 64k "music_64kbps_mono.mp3"
ffmpeg -n -i "music.mp3" -map 0:a:0 -vn -ac 1 -ar 24000 -c:a libmp3lame -b:a 64k "music_64kbps_mono.mp3"

ffprobe -v error -select_streams a:0 -show_entries stream=codec_name,sample_rate,channels,bit_rate -of default=noprint_wrappers=1 "music_64kbps_mono.mp3"
```

Use **one** conversion command for the appropriate source. `-n` prevents
accidental overwrites. Expect `codec_name=mp3`, `sample_rate=24000`,
`channels=1`, `bit_rate=64000`. Container tags/padding can make whole-file average
bitrate differ slightly. See the [FFmpeg audio option documentation](https://ffmpeg.org/ffmpeg.html#Audio-Options).

A PCM WAV does not acquire a 64 kbps bitrate by setting `-b:a 64k`; uncompressed
PCM bitrate is sample rate × bit depth × channels. For example, decoded 24 kHz,
16-bit mono PCM is 384 kbps. Decode music in small chunks into an I2S DMA queue;
do not expand an entire soundtrack into RAM or block the rendering loop on
playback. Feed the enabled left channel of the MAX98357A.

The z1 launcher's Helix/I2S implementation
is a further example, but its player/metadata are specialized to its existing
32 kbps asset. Adapting it for new tracks requires updating its format checks,
compressed-frame staging size and metadata; simply replacing that MP3 is not
sufficient. The starter deliberately ships without a decoder or music asset.

## Game resources and timing

Embed read-only assets in the application firmware and keep mutable scores and settings in NVS. Reuse working buffers across frames. Advance gameplay from elapsed time independently of display completion so slow transfers do not slow the game clock.

## App publishing and returning to the launcher

Games share the root publisher. Run `./publish.sh --build-only` (macOS) or
`.\publish.ps1 --build-only` (Windows) from this game folder. First use installs
the tools. Omit `--build-only` for an agreed USB playtest. See the
[setup and commands](../README.md#commands-for-the-agent).

### ROM output

The project emits `.pio/build/esp32-s3-n16r8/firmware.bin`. The publisher
checks its path, chip and checksum before opening a serial connection. Only
the app image is suitable for the live console. Leave the build-time partition
table, bootloader and combined image in the build directory.

### Slot allocation and return gesture

The folder name identifies the game. OTA0 holds the launcher, and games use
OTA1–OTA15. The publisher reuses a matching label, then tries an empty slot
or a new allocation. If none fits, agree with the player which installed game
to replace before supplying `--slot NUMBER`. The partition plan adds 10%
headroom rounded up to 64 KiB. When growth requires moving later games, the
publisher copies and verifies their images from highest address downward.
Keep the USB cable connected throughout the operation. After verifying the
game, the publisher selects and verifies its boot slot and resets into it.

### Shared dual-fire hold technique

Use a continuous hold of **both logical fire buttons** for these progressive
shortcuts in games with audio and a game-selection menu:

| Continuous overlap | Action |
| --- | --- |
| 1 second | Toggle mute once |
| 2 seconds | Return to the app's game-selection menu |
| 3 seconds | Return to the launcher app (OTA0) |

Actions fire at their thresholds while the buttons remain down, so a three-second
hold also toggles mute and visits the game menu. Measure elapsed time from when
the second button goes down, using unsigned subtraction to handle `millis()`
rollover. Releasing either button resets the overlap timer. Latch mute and menu
actions until **both** buttons have been released; consume the chord through
staggered release so it cannot also click, pause or launch a game. Keep gesture
state across screen changes so the two-second menu action cannot reset the
three-second launcher timer.

Poll throughout boot, gameplay, pause, animations and display waits. Queue menu
navigation and apply it after the current game/render call unwinds; do not let
an interrupted animation draw over the menu or retain a paused-game flag. Keep
servicing transfers and launcher polling while navigation is pending. Reuse the
normal game-exit path to save scores and stop audio. A single fire button can
retain its game-specific action (Arcade uses a two-second single-fire hold for
pause). The reference starter has no
audio or game menu, so it implements only the launcher action; add the first two
actions when creating an app with those features.

**Every app must support holding both fire buttons continuously for three seconds
to return to the launcher.** After the hold, find OTA0, call
`esp_ota_set_boot_partition(ota0)`, and call `esp_restart()` only on success.
Release of either fire button resets the timer; consume the gesture once per hold.
Keep polling this gesture even while paused or waiting for a display transfer.
The starter implements this in [main.cpp](src/main.cpp), using the wrap-safe
[loader_return.h](src/loader_return.h). Missing/invalid OTA0 leaves the app running
and reports an error rather than restarting into an unknown image.

When adapting the starter, put game state and rules in [Game](src/game/game.h)
and draw into the canvas in [Game::draw](src/game/game.cpp). Both the console
and the [laptop harness](../harness/README.md) run this code. Advance state
in `Game::update` using the elapsed milliseconds independently of display completion. Keep input polling
and `display.poll()` frequent. Allocation or SPI errors are reported over the
115200-baud UART monitor.

## Validation

From the game folder run `./tools/test-host.sh` and `./publish.sh --build-only`
on macOS, or `.\tools\test-host.ps1` and `.\publish.ps1 --build-only` on Windows.

On macOS and Windows, the host checks use C++17, the same language standard as the laptop harness.

The host checks cover calibrated input, all four screen directions on both
sticks, RGB666 rectangle clipping and channel order, reset/wake timing, command
parameters, first-frame blanking and asynchronous block ownership using a mocked
SPI driver. They do not model electrical timing or panel scanout.

Recorded results (2026-10-07): host checks passed with AddressSanitizer and
UndefinedBehaviorSanitizer. ESP32 cross-build passed with **307,505 bytes flash**
and **19,888 bytes static RAM**. Framebuffers, staging buffers and driver
allocations are additional runtime memory. Hardware validation remains pending:
check startup, brightness/gamma, top RGB bars, screen orientation, each stick's
four directions and return
to centre, both fire indicators, and continuous animation without erase/redraw
flashes. No firmware was uploaded as part of this change.

Publisher/return-gesture revision (2026-10-10): the shared build wrapper passed
and emitted the ROM's full path; ESP32 cross-build used **308,117 bytes flash**
and **19,896 bytes static RAM**. Host checks passed for existing input/video/DMA
behaviour plus the continuous dual-fire hold, early release, rearming, one event
per hold and millisecond-counter wrap. No firmware was published during this
change; on-board return-to-launcher validation remains pending.

Indexed-region revision (2026-10-10): host checks passed for existing full-screen
output plus nonzero region origins, source stride, partial final DMA blocks,
indexed RGB666 colours and asynchronous black clearing. Reference firmware
cross-build passed with **308,937 bytes flash** and **19,920 bytes static RAM**.
No reference firmware was flashed during this revision.

Native RGB666/direct-DMA revision (2026-10-18): host checks passed with
AddressSanitizer and UndefinedBehaviorSanitizer at the requested **40 MHz**.
Coverage includes native canvas clipping/channel order, all fifteen queued
full-frame ranges (14 × 32 KiB + 2 KiB), first-frame blanking, rendering into the
second buffer during stalled DMA, final-completion ownership and descriptor
reuse. The staged transfer path and Mario's six-transaction capacity also passed.
The ESP32 cross-build and shared publisher's ROM validation passed with
**357,280 bytes flash** and **24,096 bytes static RAM** reported by PlatformIO;
the two framebuffers add 921,600 bytes of runtime PSRAM allocation.

That build used an already-installed SDK. Physical display startup, 40 MHz
stability, controls and the return gesture still require on-board validation.

Shared master-volume revision (2026-10-19): the starter reads `z1/z1_volume`
read-only at boot and documents applying it to the final PCM output. Host
checks passed with AddressSanitizer/UndefinedBehaviorSanitizer, including zero,
full and intermediate gain, signed 16-bit endpoints and invalid-value clamping.
The build-only publisher passed with **363,908 bytes flash** and **24,176 bytes
static RAM** reported by PlatformIO. The starter still has no audio track;
no firmware was flashed and no speaker behaviour was verified on hardware.
