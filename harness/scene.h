#pragma once
#include <array>
#include <chrono>
#include <cstdint>
#include <string>
#include <vector>
#include "loader_return.h"

struct Box {
  double x, y, w, h;
  bool contains(double px, double py) const {
    return px >= x && px < x + w && py >= y && py < y + h;
  }
};

enum class Fill { None, White, Black };

struct Painter {
  // Rounded rectangles and circles use a two-device-pixel stroke.
  virtual void shape(Box b, double radius, Fill fill = Fill::None) = 0;
  virtual void label(Box b, double size, const std::string& text, bool bold = false,
                     bool inverse = false) = 0;
  virtual void image(Box b, const uint8_t* rgb) = 0;
  virtual ~Painter() = default;
};

enum Key { W, A, S, D, Up, Left, Down, Right, Space, Return, KeyCount };
using Frame = void (*)(uint8_t*, uint32_t, uint32_t, int, int, int, int, int, int);
using Select = void (*)(int);
using Poll = int (*)(Frame*, char*, int);

class Scene {
 public:
  Scene(const char** names, int count, int initial, Select select, Poll poll);
  void draw(Painter& p, double width, double height);
  void click(double x, double y);
  bool tick();  // false closes this instance on restart
  void key(Key k, bool down) { keys[k] = down; }
  void release();
  void library();

 private:
  void open(int index);
  std::vector<std::string> games;
  struct Tile {
    Box box;
    int index;
  };
  std::vector<Tile> tiles;
  Box previous{}, next{}, back{};
  int page = 0, selected = -1;
  Select select;
  Poll poll;
  Frame frame = nullptr;
  std::string error;
  std::array<bool, KeyCount> keys{};
  LoaderReturnGesture gesture;
  std::chrono::steady_clock::time_point start;
  uint32_t last = 0;
  std::vector<uint8_t> pixels;
};

#if defined(_WIN32)
#define Z1_WINDOW extern "C" __declspec(dllexport)
#elif defined(__APPLE__)
#define Z1_WINDOW extern "C" __attribute__((visibility("default")))
#endif
Z1_WINDOW int z1_window(const char** names, int count, int initial, Select select, Poll poll);
