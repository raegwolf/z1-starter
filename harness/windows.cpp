#if defined(_WIN32)
#define NOMINMAX
#include <windows.h>
#include <windowsx.h>
#include <gdiplus.h>
#include "scene.h"
#include "video.h"
#include <algorithm>
using namespace Gdiplus;

class WinPainter final : public Painter {
  Graphics& g;

 public:
  explicit WinPainter(Graphics& graphics) : g(graphics) {
    g.SetSmoothingMode(SmoothingModeAntiAlias);
    g.SetTextRenderingHint(TextRenderingHintAntiAliasGridFit);
  }
  void shape(Box b, double r, Fill fill) override {
    REAL x = b.x, y = b.y, w = b.w, h = b.h, d = 2 * r;
    GraphicsPath path;
    if (r == 0)
      path.AddRectangle(RectF(x, y, w, h));
    else {
      path.AddArc(x, y, d, d, 180, 90);
      path.AddArc(x + w - d, y, d, d, 270, 90);
      path.AddArc(x + w - d, y + h - d, d, d, 0, 90);
      path.AddArc(x, y + h - d, d, d, 90, 90);
      path.CloseFigure();
    }
    SolidBrush brush(fill == Fill::Black ? Color::Black : Color::White);
    Pen pen(Color::White, 2.f);
    if (fill != Fill::None) g.FillPath(&brush, &path);
    g.DrawPath(&pen, &path);
  }
  void label(Box b, double size, const std::string& text, bool bold, bool inverse) override {
    int n = MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), nullptr, 0);
    std::wstring wide(n, L' ');
    MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), wide.data(), n);
    Font font(L"Segoe UI", REAL(size), bold ? FontStyleBold : FontStyleRegular, UnitPixel);
    StringFormat format;
    format.SetAlignment(StringAlignmentCenter);
    format.SetLineAlignment(StringAlignmentCenter);
    format.SetTrimming(StringTrimmingEllipsisCharacter);
    SolidBrush brush(inverse ? Color::Black : Color::White);
    g.DrawString(wide.data(), n, &font, RectF(b.x, b.y, b.w, b.h), &format, &brush);
  }
  void image(Box b, const uint8_t* rgb) override {
    static std::vector<uint8_t> bgr(video::kFrameBytes);
    for (size_t i = 0; i < bgr.size(); i += 3) {
      bgr[i] = rgb[i + 2];
      bgr[i + 1] = rgb[i + 1];
      bgr[i + 2] = rgb[i];
    }
    Bitmap bitmap(video::kWidth, video::kHeight, video::kWidth * 3, PixelFormat24bppRGB,
                  bgr.data());
    g.SetInterpolationMode(InterpolationModeNearestNeighbor);
    g.SetPixelOffsetMode(PixelOffsetModeHalf);
    g.DrawImage(&bitmap, RectF(b.x, b.y, b.w, b.h), 0.f, 0.f, REAL(video::kWidth),
                REAL(video::kHeight), UnitPixel);
  }
};

static LRESULT CALLBACK events(HWND win, UINT msg, WPARAM wp, LPARAM lp) {
  if (msg == WM_NCCREATE) {
    auto* cs = reinterpret_cast<CREATESTRUCTW*>(lp);
    SetWindowLongPtrW(win, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
  }
  auto* scene = reinterpret_cast<Scene*>(GetWindowLongPtrW(win, GWLP_USERDATA));
  if (!scene) return DefWindowProcW(win, msg, wp, lp);
  switch (msg) {
    case WM_GETMINMAXINFO:
      reinterpret_cast<MINMAXINFO*>(lp)->ptMinTrackSize = {580, 410};
      return 0;
    case WM_KILLFOCUS:
      scene->release();
      return 0;
    case WM_LBUTTONDOWN:
      scene->click(GET_X_LPARAM(lp), GET_Y_LPARAM(lp));
      return 0;
    case WM_KEYDOWN:
    case WM_KEYUP: {
      if (wp == VK_ESCAPE && msg == WM_KEYDOWN) scene->library();
      const int codes[] = {'W',     'A',     'S',      'D',      VK_UP,
                           VK_LEFT, VK_DOWN, VK_RIGHT, VK_SPACE, VK_RETURN};
      for (int i = 0; i < KeyCount; ++i)
        if (wp == WPARAM(codes[i])) scene->key(Key(i), msg == WM_KEYDOWN);
      return 0;
    }
    case WM_TIMER:
      if (!scene->tick())
        DestroyWindow(win);
      else
        InvalidateRect(win, nullptr, FALSE);
      return 0;
    case WM_ERASEBKGND:
      return 1;
    case WM_PAINT: {
      PAINTSTRUCT ps;
      HDC dc = BeginPaint(win, &ps);
      RECT area;
      GetClientRect(win, &area);
      if (area.right && area.bottom) {
        Bitmap buffer(area.right, area.bottom, PixelFormat32bppPARGB);
        {
          Graphics canvas(&buffer);
          canvas.Clear(Color::Black);
          WinPainter painter(canvas);
          scene->draw(painter, area.right, area.bottom);
        }
        Graphics screen(dc);
        screen.DrawImage(&buffer, 0, 0, area.right, area.bottom);
      }
      EndPaint(win, &ps);
      return 0;
    }
    case WM_DESTROY:
      PostQuitMessage(0);
      return 0;
  }
  return DefWindowProcW(win, msg, wp, lp);
}

Z1_WINDOW int z1_window(const char** names, int count, int initial, Select select, Poll poll) {
  SetProcessDPIAware();
  GdiplusStartupInput input;
  ULONG_PTR token;
  if (GdiplusStartup(&token, &input, nullptr) != Ok) return 1;
  Scene scene(names, count, initial, select, poll);
  WNDCLASSW wc{};
  wc.lpfnWndProc = events;
  wc.hInstance = GetModuleHandleW(nullptr);
  wc.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
  wc.lpszClassName = L"z1GameHarness";
  RegisterClassW(&wc);
  HWND win = CreateWindowW(wc.lpszClassName, L"z1 game harness", WS_OVERLAPPEDWINDOW, CW_USEDEFAULT,
                           CW_USEDEFAULT, 1100, 660, nullptr, nullptr, wc.hInstance, &scene);
  if (win) {
    ShowWindow(win, SW_SHOW);
    SetTimer(win, 1, 16, nullptr);
    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
      TranslateMessage(&msg);
      DispatchMessageW(&msg);
    }
  }
  UnregisterClassW(wc.lpszClassName, wc.hInstance);
  GdiplusShutdown(token);
  return win ? 0 : 1;
}
#endif
