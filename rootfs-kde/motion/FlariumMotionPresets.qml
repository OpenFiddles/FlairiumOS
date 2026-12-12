// Flarium Motion presets -- the named moves every surface shares.
// Alyshia, 2026-12-12: boot stamps down, blur-to-unblur, notifications,
// and more. Solid OpenFiddles palette, NO liquid glass: blur exists only
// as a brief transition (focus arriving), never as a resting surface.
// All presets are springs: interruptible, velocity-preserving, vsync
// driven (60/120Hz identical feel). Retarget mid-flight, never jump.
import QtQuick
QtObject {
    // 1. Boot stamp: desktop lands from 1.06 scale + 24px drop, firm spring,
    //    panel follows 60ms later. Feels planted, not floaty.
    readonly property var bootStamp: ({ fromScale: 1.06, fromY: 24, spring: 4.2, damping: 0.38, panelDelayMs: 60 })
    // 2. Blur-to-unblur: focus transition only. Radius 18 -> 0, scale
    //    0.985 -> 1, 280ms. Resting state is always sharp + solid.
    readonly property var focusUnblur: ({ fromBlur: 18, toBlur: 0, fromScale: 0.985, durationMs: 280 })
    // 3. Notification: slides in from the right edge with spring overshoot,
    //    stack pushes down; dismiss flicks right with gesture velocity.
    readonly property var notification: ({ fromX: 420, spring: 3.6, damping: 0.34, stackPushPx: 12 })
    // 4. Window open/close (KWin effect mirrors these numbers).
    readonly property var windowOpen: ({ fromScale: 0.92, durationMs: 320, curve: "OutBack" })
    readonly property var windowClose: ({ toScale: 0.94, durationMs: 220, curve: "InCubic" })
    // 5. Workspace: shared-element slide, spring, parallax 0.85 on wallpaper.
    readonly property var workspace: ({ spring: 3.0, damping: 0.36, wallpaperParallax: 0.85 })
    // 6. App launch: icon morphs into window (shared element), corner
    //    radius 18 -> 24, content cross-fades in the last 40%.
    readonly property var appLaunch: ({ spring: 3.4, damping: 0.33, fromRadius: 18, toRadius: 24 })
    // 7. Lock/unlock: lock sheet springs up with gesture velocity;
    //    unlock reveals desktop already stamped (no re-animation).
    readonly property var lockSheet: ({ spring: 3.8, damping: 0.35 })
    // 8. Setup steps: card slides + fades, sidebar indicator springs
    //    between steps; Back reverses with same spring.
    readonly property var setupStep: ({ fromX: 64, spring: 3.2, damping: 0.34 })
}
