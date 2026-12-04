#if defined(__APPLE__)
#import <Cocoa/Cocoa.h>
#include "scene.h"
#include "video.h"

static NSRect rect(Box b) { return NSMakeRect(b.x, b.y, b.w, b.h); }

class MacPainter final : public Painter {
  double stroke;

 public:
  explicit MacPainter(double backingScale) : stroke(2. / backingScale) {}
  void shape(Box b, double r, Fill fill) override {
    NSBezierPath* path = [NSBezierPath bezierPathWithRoundedRect:rect(b) xRadius:r yRadius:r];
    if (fill != Fill::None) {
      [(fill == Fill::White ? NSColor.whiteColor : NSColor.blackColor) setFill];
      [path fill];
    }
    [NSColor.whiteColor setStroke];
    path.lineWidth = stroke;
    [path stroke];
  }
  void label(Box b, double size, const std::string& text, bool bold, bool inverse) override {
    NSString* string = [NSString stringWithUTF8String:text.c_str()];
    NSMutableParagraphStyle* style = [NSMutableParagraphStyle new];
    style.alignment = NSTextAlignmentCenter;
    NSDictionary* attrs = @{
      NSFontAttributeName :
          [NSFont systemFontOfSize:size weight:bold ? NSFontWeightSemibold : NSFontWeightRegular],
      NSParagraphStyleAttributeName : style,
      NSForegroundColorAttributeName : inverse ? NSColor.blackColor : NSColor.whiteColor
    };
    auto flags = NSStringDrawingUsesLineFragmentOrigin | NSStringDrawingTruncatesLastVisibleLine;
    CGFloat height = ceil([string boundingRectWithSize:NSMakeSize(b.w, b.h)
                                               options:flags
                                            attributes:attrs]
                              .size.height);
    [string drawWithRect:NSMakeRect(b.x, b.y + (b.h - height) / 2, b.w, height)
                 options:flags
              attributes:attrs];
  }
  void image(Box b, const uint8_t* rgb) override {
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGDataProviderRef provider =
        CGDataProviderCreateWithData(nullptr, rgb, video::kFrameBytes, nullptr);
    CGImageRef bitmap =
        CGImageCreate(video::kWidth, video::kHeight, 8, 24, video::kWidth * 3, space,
                      kCGImageAlphaNone, provider, nullptr, false, kCGRenderingIntentDefault);
    CGContextRef ctx = NSGraphicsContext.currentContext.CGContext;
    CGContextSaveGState(ctx);
    CGContextTranslateCTM(ctx, b.x, b.y + b.h);
    CGContextScaleCTM(ctx, 1, -1);
    CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
    CGContextDrawImage(ctx, CGRectMake(0, 0, b.w, b.h), bitmap);
    CGContextRestoreGState(ctx);
    CGImageRelease(bitmap);
    CGDataProviderRelease(provider);
    CGColorSpaceRelease(space);
  }
};

@interface HarnessView : NSView <NSWindowDelegate>
@property(nonatomic, assign) Scene* scene;
@end

@implementation HarnessView
- (BOOL)isFlipped {
  return YES;
}
- (BOOL)acceptsFirstResponder {
  return YES;
}
- (void)drawRect:(NSRect)dirty {
  [NSColor.blackColor setFill];
  NSRectFill(dirty);
  MacPainter painter(self.window.backingScaleFactor);
  self.scene->draw(painter, self.bounds.size.width, self.bounds.size.height);
}
- (void)mouseDown:(NSEvent*)event {
  NSPoint p = [self convertPoint:event.locationInWindow fromView:nil];
  self.scene->click(p.x, p.y);
  self.needsDisplay = YES;
}
- (void)handle:(NSEvent*)event down:(BOOL)down {
  NSString* chars = event.charactersIgnoringModifiers.lowercaseString;
  if (!chars.length) return;
  switch ([chars characterAtIndex:0]) {
    case 27:
      if (down) self.scene->library();
      return;
    case 'w':
      self.scene->key(W, down);
      break;
    case 'a':
      self.scene->key(A, down);
      break;
    case 's':
      self.scene->key(S, down);
      break;
    case 'd':
      self.scene->key(D, down);
      break;
    case NSUpArrowFunctionKey:
      self.scene->key(Up, down);
      break;
    case NSLeftArrowFunctionKey:
      self.scene->key(Left, down);
      break;
    case NSDownArrowFunctionKey:
      self.scene->key(Down, down);
      break;
    case NSRightArrowFunctionKey:
      self.scene->key(Right, down);
      break;
    case ' ':
      self.scene->key(Space, down);
      break;
    case '\r':
    case 3:
      self.scene->key(Return, down);
      break;
  }
}
- (void)keyDown:(NSEvent*)event {
  [self handle:event down:YES];
}
- (void)keyUp:(NSEvent*)event {
  [self handle:event down:NO];
}
- (void)windowDidResignKey:(NSNotification*)note {
  self.scene->release();
}
- (void)windowWillClose:(NSNotification*)note {
  [NSApp stop:nil];
  // A timer can close the window during a restart. Wake AppKit's event wait.
  [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined
                                      location:NSZeroPoint
                                 modifierFlags:0
                                     timestamp:0
                                  windowNumber:0
                                       context:nil
                                       subtype:0
                                         data1:0
                                         data2:0]
           atStart:YES];
}
@end

Z1_WINDOW int z1_window(const char** names, int count, int initial, Select select, Poll poll) {
  @autoreleasepool {
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    Scene scene(names, count, initial, select, poll);
    NSRect size = NSMakeRect(0, 0, 1100, 630);
    NSWindow* window = [[NSWindow alloc]
        initWithContentRect:size
                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                            NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
                    backing:NSBackingStoreBuffered
                      defer:NO];
    window.title = @"z1 game harness";
    window.releasedWhenClosed = NO;
    window.contentMinSize = NSMakeSize(560, 360);
    HarnessView* view = [[HarnessView alloc] initWithFrame:size];
    view.scene = &scene;
    window.contentView = view;
    window.delegate = view;
    [window makeFirstResponder:view];
    [window center];
    [window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    NSTimer* timer = [NSTimer scheduledTimerWithTimeInterval:1. / 60
                                                     repeats:YES
                                                       block:^(NSTimer* __unused t) {
                                                         if (!view.scene->tick())
                                                           [window close];
                                                         else
                                                           view.needsDisplay = YES;
                                                       }];
    [NSApp run];
    [timer invalidate];
    window.delegate = nil;
    view.scene = nullptr;
  }
  return 0;
}
#endif
