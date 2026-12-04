#include "game/game.h"
#include <memory>

#if defined(_WIN32)
#define Z1_EXPORT extern "C" __declspec(dllexport)
#elif defined(__APPLE__)
#define Z1_EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace {
std::unique_ptr<Game> game;
}

Z1_EXPORT void z1_start() { game = std::make_unique<Game>(); }

Z1_EXPORT void z1_frame(uint8_t* pixels, uint32_t now, uint32_t elapsed, int lx, int ly, int lf,
                        int rx, int ry, int rf) {
  game->update({lx, ly, lf != 0}, {rx, ry, rf != 0}, elapsed);
  video::Rgb666Canvas canvas{pixels};
  game->draw(canvas, now);
}

Z1_EXPORT void z1_stop() { game.reset(); }
