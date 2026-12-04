#include "scene.h"
#include "video.h"
#include <algorithm>

Scene::Scene(const char** names, int count, int initial, Select build, Poll status)
    : select(build), poll(status), pixels(video::kFrameBytes) {
  for (int i = 0; i < count; ++i) games.emplace_back(names[i]);
  if (initial >= 0) open(initial);
}

void Scene::release() {
  keys.fill(false);
  gesture = {};
}

void Scene::open(int index) {
  release();
  selected = index;
  frame = nullptr;
  error.clear();
  select(index);
}

void Scene::library() {
  release();
  selected = -1;
  frame = nullptr;
  error.clear();
  select(-1);
}

bool Scene::tick() {
  char message[512]{};
  int status = poll(&frame, message, sizeof(message));
  if (status == -2) return false;
  if (status < 0) error = message;
  auto current = std::chrono::steady_clock::now();
  if (status == 1) {
    start = current;
    last = 0;
  }
  if (frame) {
    auto now =
        uint32_t(std::chrono::duration_cast<std::chrono::milliseconds>(current - start).count());
    if (gesture.update(keys[Space], keys[Return], now)) {
      library();
    } else {
      frame(pixels.data(), now, now - last, 100 * (keys[D] - keys[A]), 100 * (keys[S] - keys[W]),
            keys[Space], 100 * (keys[Right] - keys[Left]), 100 * (keys[Down] - keys[Up]),
            keys[Return]);
      last = now;
    }
  }
  return true;
}

void Scene::click(double x, double y) {
  if (selected >= 0) {
    if (back.contains(x, y)) library();
    return;
  }
  for (const auto& tile : tiles) {
    if (tile.box.contains(x, y)) {
      open(tile.index);
      return;
    }
  }
  if (previous.contains(x, y)) --page;
  if (next.contains(x, y)) ++page;
}

void Scene::draw(Painter& p, double w, double h) {
  if (selected < 0) {
    const double inset = 24;
    p.label({inset, 22, w - 2 * inset, 44}, 28, "Games", true);
    tiles.clear();
    previous = next = {};
    if (games.empty()) {
      p.label({inset, h / 2 - 38, w - 2 * inset, 32}, 21, "No games yet", true);
      p.label({inset, h / 2, w - 2 * inset, 48}, 15,
              "Create a game with new-game, then start the harness.");
      return;
    }
    int cols = std::max(1, int((w - 2 * inset) / 205));
    int rows = std::max(1, int((h - 150) / 98));
    int capacity = cols * rows;
    page = std::clamp(page, 0, (int(games.size()) - 1) / capacity);
    double step = (w - 2 * inset) / cols;
    for (int n = 0; n < capacity && page * capacity + n < int(games.size()); ++n) {
      int index = page * capacity + n;
      Box b{inset + (n % cols) * step, 82. + (n / cols) * 98, step - 12, 82};
      tiles.push_back({b, index});
      p.shape(b, 10);
      p.label({b.x + 6, b.y, b.w - 12, b.h}, 18, games[index], true);
    }
    if (page) previous = {inset, h - 52, 104, 36};
    if ((page + 1) * capacity < int(games.size())) next = {w - inset - 104, h - 52, 104, 36};
    if (previous.w) {
      p.shape(previous, 8);
      p.label(previous, 14, "Previous");
    }
    if (next.w) {
      p.shape(next, 8);
      p.label(next, 14, "Next");
    }
    return;
  }

  back = {18, 14, 96, 34};
  p.shape(back, 8);
  p.label(back, 14, "Esc  Games");
  p.label({122, 12, std::max(0., w - 244), 38}, 20, games[selected], true);
  // Orthographic +Z view. Both v12 end arcs share centres at x = +/-51 mm.
  double scale = std::min((w - 40) / 184., (h - 86) / 94.);
  double cx = w / 2, cy = 60 + (h - 60) / 2 + 3 * scale;
  auto box = [&](double x, double y, double width, double height) -> Box {
    return {cx + x * scale, cy + y * scale, width * scale, height * scale};
  };
  for (int side : {-1, 1}) {
    Box tab = box(side * 63 - 6, -46, 12, 8);
    p.shape(tab, 0, keys[side < 0 ? Space : Return] ? Fill::White : Fill::None);
    p.label(box(side * 63 - 15, -54, 30, 7), std::clamp(3 * scale, 10., 18.),
            side < 0 ? "Space" : "Return", true);
  }
  p.shape(box(-92, -41, 184, 82), 41 * scale, Fill::Black);
  p.shape(box(-89, -38, 178, 76), 38 * scale);
  for (int side : {-1, 1}) {
    double x = side * 65;
    p.shape(box(x - 13, -13, 26, 26), 13 * scale);
    const std::array<Key, 4> directions =
        side < 0 ? std::array<Key, 4>{W, A, S, D} : std::array<Key, 4>{Up, Left, Down, Right};
    const char* labels[] = {"W", "A", "S", "D", "↑", "←", "↓", "→"};
    const int dx[] = {0, -7, 0, 7}, dy[] = {-7, 0, 7, 0};
    for (int i = 0; i < 4; ++i) {
      Box keyBox = box(x + dx[i] - 3.3, dy[i] - 3.3, 6.6, 6.6);
      bool held = keys[directions[i]];
      if (held) p.shape(keyBox, keyBox.h / 2, Fill::White);
      p.label(keyBox, std::clamp(3.5 * scale, 9., 22.), labels[(side < 0 ? 0 : 4) + i], true, held);
    }
  }
  Box screen = box(-39, -26.5, 78, 53);
  if (frame) p.image(box(-39, -26, 78, 52), pixels.data());
  p.shape(screen, 0);
  if (!frame)
    p.label({screen.x + 8, screen.y, screen.w - 16, screen.h}, 15,
            error.empty() ? "Opening game…" : error);
}
