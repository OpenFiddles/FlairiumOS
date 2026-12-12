/* Flarium Motion -- Apple-quality animation on KWin/Wayland.
   SPDX-License-Identifier: GPL-2.0-or-later
   Spring physics: KWin scripted effects take QEasingCurve, so the spring is
   expressed as OutBack (overshoot = underdamped spring settle) for open and
   InCubic for close, with durations tuned at 60/120Hz (animationTime scales
   with AnimationDurationFactor; KWin drives at display refresh, vsync-locked).
   Interruptible: a grab (user drag / another effect) cancels instantly, and
   close cancels an in-flight open. Solid only: NO blur/contrast roles are
   forced (stock Scale forces WindowForceBlurRole -- we deliberately don't).
   Shared-element: windows scale from 0.92 about their centre with opacity,
   so the eye tracks the same element growing into place. */
"use strict";
const blacklist = ["ksmserver ksmserver","ksmserver-logout-greeter ksmserver-logout-greeter",
  "ksplashqml ksplashqml","spectacle spectacle","spectacle org.kde.spectacle"];
class FlariumMotion {
    constructor() {
        effect.configChanged.connect(this.loadConfig.bind(this));
        effects.windowAdded.connect(this.slotWindowAdded.bind(this));
        effects.windowClosed.connect(this.slotWindowClosed.bind(this));
        effects.windowDataChanged.connect(this.slotWindowDataChanged.bind(this));
        this.loadConfig();
    }
    loadConfig() {
        this.openDuration = animationTime(effect.readConfig("OpenDuration", 320) || 320);
        this.closeDuration = animationTime(effect.readConfig("CloseDuration", 220) || 220);
        this.inScale = effect.readConfig("InScale", 0.92);
        this.outScale = effect.readConfig("OutScale", 0.94);
    }
    static isMotionWindow(w) {
        if (w.windowClass == "plasmashell plasmashell" || w.windowClass == "plasmashell org.kde.plasmashell")
            return w.hasDecoration;
        if (blacklist.indexOf(w.windowClass) != -1) return false;
        if (w.hasDecoration) return true;
        if (w.popupWindow || w.lockScreen || w.outline || !w.managed) return false;
        return w.normalWindow || w.dialog;
    }
    slotWindowAdded(w) {
        if (effects.hasActiveFullScreenEffect || !FlariumMotion.isMotionWindow(w) || !w.visible) return;
        if (effect.isGrabbed(w, Effect.WindowAddedGrabRole)) return;
        w.flariumIn = animate({ window: w, curve: QEasingCurve.OutBack, duration: this.openDuration,
            animations: [ {type: Effect.Scale, from: this.inScale}, {type: Effect.Opacity, from: 0} ] });
    }
    slotWindowClosed(w) {
        if (effects.hasActiveFullScreenEffect || !FlariumMotion.isMotionWindow(w)) return;
        if (!w.visible || w.skipsCloseAnimation) return;
        if (effect.isGrabbed(w, Effect.WindowClosedGrabRole)) return;
        if (w.flariumIn) { cancel(w.flariumIn); delete w.flariumIn; }  // interruptible
        w.flariumOut = animate({ window: w, curve: QEasingCurve.InCubic, duration: this.closeDuration,
            animations: [ {type: Effect.Scale, to: this.outScale}, {type: Effect.Opacity, to: 0} ] });
    }
    slotWindowDataChanged(w, role) {
        if (role == Effect.WindowAddedGrabRole && w.flariumIn && effect.isGrabbed(w, role)) {
            cancel(w.flariumIn); delete w.flariumIn;
        } else if (role == Effect.WindowClosedGrabRole && w.flariumOut && effect.isGrabbed(w, role)) {
            cancel(w.flariumOut); delete w.flariumOut;
        }
    }
}
new FlariumMotion();
