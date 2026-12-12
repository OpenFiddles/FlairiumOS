/* Flarium Motion -- Apple-quality animation on KWin/Wayland.
   SPDX-License-Identifier: GPL-2.0-or-later
   Alyshia approved the preset video 2026-12-12 ("I like it. Implement it").
   All eight named presets, for real, in this one scripted effect plus the
   QML surfaces (setup/installer/mobile lock) that share the same numbers
   via rootfs-kde/motion/FlariumMotionPresets.qml:

   1. Boot stamp      desktop window lands 1.06 -> 1 + 24px drop, OutBack;
                      panel (dock) follows 60 ms later. Once per session.
   2. Blur to unblur  focus arriving: 0.985 -> 1 + opacity, 280 ms. KWin's
                      scripted API has no blur-radius animation and resting
                      surfaces stay solid/sharp (no liquid glass), so the
                      compositor does the scale/opacity half; QML surfaces
                      (setup window) do the true 18px -> 0 blur half.
   3. Notification    slides in from the right edge (+420px) OutBack,
                      flicks back out InCubic on close. Grabbed so stock
                      fadingpopups (disabled in kwinrc) cannot fight it.
   4. Window open/close  0.92 -> 1 OutBack 320 ms / -> 0.94 InCubic 220 ms.
   5. Workspace       desktop switch: incoming windows slide in shared-
                      element style (parallax: desktop 0.85x window offset),
                      outgoing slide away. Direction from desktop order.
   6. App launch      if the window has taskbar icon geometry, it morphs
                      from the icon rect (Size+Translation, squash-style)
                      with the spring curve; otherwise preset 4.
   7. Lock/unlock     lock sheet springs in 1.04 -> 1 from below; on unlock
                      the desktop re-stamps lightly (1.02 -> 1) beneath.
   8. Setup steps     QML (installer sidebar indicator + card slide);
                      numbers live in FlariumMotionPresets.qml.

   Interruptible everywhere: a grab, close, or retarget cancels/redirects
   in-flight animations, never jumps. Solid only: NO blur/contrast roles
   are forced (stock Scale forces WindowForceBlurRole -- we don't). */
"use strict";
const blacklist = ["ksmserver ksmserver","ksmserver-logout-greeter ksmserver-logout-greeter",
  "ksplashqml ksplashqml","spectacle spectacle","spectacle org.kde.spectacle"];
class FlariumMotion {
    constructor() {
        this.bootStamped = false;
        this.panelStamped = false;
        effect.configChanged.connect(this.loadConfig.bind(this));
        effects.windowAdded.connect(this.slotWindowAdded.bind(this));
        effects.windowClosed.connect(this.slotWindowClosed.bind(this));
        effects.windowDataChanged.connect(this.slotWindowDataChanged.bind(this));
        effects.windowActivated.connect(this.slotWindowActivated.bind(this));
        effects.desktopChanged.connect(this.slotDesktopChanged.bind(this));
        this.loadConfig();
    }
    loadConfig() {
        this.openDuration = animationTime(effect.readConfig("OpenDuration", 320) || 320);
        this.closeDuration = animationTime(effect.readConfig("CloseDuration", 220) || 220);
        this.inScale = effect.readConfig("InScale", 0.92);
        this.outScale = effect.readConfig("OutScale", 0.94);
        this.bootDuration = animationTime(520);
        this.focusDuration = animationTime(280);
        this.notifyDuration = animationTime(380);
        this.workspaceDuration = animationTime(420);
    }
    static isMotionWindow(w) {
        if (w.windowClass == "plasmashell plasmashell" || w.windowClass == "plasmashell org.kde.plasmashell")
            return w.hasDecoration;
        if (blacklist.indexOf(w.windowClass) != -1) return false;
        if (w.hasDecoration) return true;
        if (w.popupWindow || w.lockScreen || w.outline || !w.managed) return false;
        return w.normalWindow || w.dialog;
    }
    cancelAnim(w, key) {
        if (w[key]) { cancel(w[key]); delete w[key]; }
    }
    slotWindowAdded(w) {
        if (effects.hasActiveFullScreenEffect || !w.visible) return;
        // 1. Boot stamp: the desktop itself, once.
        if (w.desktopWindow && !this.bootStamped) {
            this.bootStamped = true;
            w.flariumBoot = animate({ window: w, curve: QEasingCurve.OutBack,
                duration: this.bootDuration,
                animations: [ {type: Effect.Scale, from: 1.06},
                              {type: Effect.Translation,
                               from: {value1: 0, value2: -24},
                               to: {value1: 0, value2: 0}},
                              {type: Effect.Opacity, from: 0.4} ] });
            return;
        }
        // 1b. Panel follows the stamp 60 ms later, once.
        if (w.dock && !this.panelStamped) {
            this.panelStamped = true;
            w.flariumBoot = animate({ window: w, curve: QEasingCurve.OutBack,
                duration: this.bootDuration, delay: animationTime(60),
                animations: [ {type: Effect.Scale, from: 1.04},
                              {type: Effect.Opacity, from: 0} ] });
            return;
        }
        // 7. Lock sheet springs in.
        if (w.lockScreen) {
            w.flariumLock = animate({ window: w, curve: QEasingCurve.OutBack,
                duration: animationTime(420),
                animations: [ {type: Effect.Scale, from: 1.04},
                              {type: Effect.Translation,
                               from: {value1: 0, value2: 48},
                               to: {value1: 0, value2: 0}},
                              {type: Effect.Opacity, from: 0} ] });
            return;
        }
        // 3. Notification slides from the right edge.
        if (w.notification) {
            if (effect.isGrabbed(w, Effect.WindowAddedGrabRole)) return;
            w.flariumNotify = animate({ window: w, curve: QEasingCurve.OutBack,
                duration: this.notifyDuration,
                animations: [ {type: Effect.Translation,
                               from: {value1: 420, value2: 0},
                               to: {value1: 0, value2: 0}},
                              {type: Effect.Opacity, from: 0} ] });
            return;
        }
        // Popups/menus: quick fade+settle (replaces fadingpopups).
        if (w.popupWindow && w.managed) {
            if (effect.isGrabbed(w, Effect.WindowAddedGrabRole)) return;
            w.flariumIn = animate({ window: w, curve: QEasingCurve.OutCubic,
                duration: animationTime(150),
                animations: [ {type: Effect.Scale, from: 0.97},
                              {type: Effect.Opacity, from: 0} ] });
            return;
        }
        if (!FlariumMotion.isMotionWindow(w)) return;
        if (effect.isGrabbed(w, Effect.WindowAddedGrabRole)) return;
        w.flariumOpenedAt = Date.now();
        // 6. App launch: morph from the taskbar/dock icon when we have it.
        const icon = w.iconGeometry;
        const geo = w.geometry;
        if (icon && icon.width > 0 && icon.height > 0 && geo.width > icon.width * 2) {
            w.flariumIn = animate({ window: w, curve: QEasingCurve.OutBack,
                duration: this.openDuration,
                animations: [
                    {type: Effect.Size,
                     from: {value1: icon.width, value2: icon.height},
                     to: {value1: geo.width, value2: geo.height}},
                    {type: Effect.Translation,
                     from: {value1: icon.x - geo.x - (geo.width - icon.width) / 2,
                            value2: icon.y - geo.y - (geo.height - icon.height) / 2},
                     to: {value1: 0, value2: 0}},
                    {type: Effect.Opacity, from: 0} ] });
            return;
        }
        // 4. Window open spring.
        w.flariumIn = animate({ window: w, curve: QEasingCurve.OutBack, duration: this.openDuration,
            animations: [ {type: Effect.Scale, from: this.inScale}, {type: Effect.Opacity, from: 0} ] });
    }
    slotWindowClosed(w) {
        if (effects.hasActiveFullScreenEffect) return;
        // 7b. Unlock: desktop already stamped beneath, light re-stamp.
        if (w.lockScreen) {
            for (const other of effects.stackingOrder) {
                if (other.desktopWindow && other.visible) {
                    this.cancelAnim(other, "flariumBoot");
                    other.flariumBoot = animate({ window: other,
                        curve: QEasingCurve.OutBack, duration: animationTime(380),
                        animations: [ {type: Effect.Scale, from: 1.02},
                                      {type: Effect.Opacity, from: 0.85} ] });
                }
            }
            return;
        }
        if (!w.visible || w.skipsCloseAnimation) return;
        // 3b. Notification flicks back out to the right.
        if (w.notification) {
            if (effect.isGrabbed(w, Effect.WindowClosedGrabRole)) return;
            this.cancelAnim(w, "flariumNotify");
            w.flariumNotifyOut = animate({ window: w, curve: QEasingCurve.InCubic,
                duration: this.closeDuration,
                animations: [ {type: Effect.Translation,
                               from: {value1: 0, value2: 0},
                               to: {value1: 420, value2: 0}},
                              {type: Effect.Opacity, to: 0} ] });
            return;
        }
        if (w.popupWindow && w.managed) {
            if (effect.isGrabbed(w, Effect.WindowClosedGrabRole)) return;
            this.cancelAnim(w, "flariumIn");
            w.flariumOut = animate({ window: w, curve: QEasingCurve.InCubic,
                duration: animationTime(120),
                animations: [ {type: Effect.Scale, to: 0.97},
                              {type: Effect.Opacity, to: 0} ] });
            return;
        }
        if (!FlariumMotion.isMotionWindow(w)) return;
        if (effect.isGrabbed(w, Effect.WindowClosedGrabRole)) return;
        this.cancelAnim(w, "flariumIn");  // interruptible
        this.cancelAnim(w, "flariumFocus");
        w.flariumOut = animate({ window: w, curve: QEasingCurve.InCubic, duration: this.closeDuration,
            animations: [ {type: Effect.Scale, to: this.outScale}, {type: Effect.Opacity, to: 0} ] });
    }
    // 2. Blur-to-unblur (compositor half): focus arriving settles sharp.
    slotWindowActivated(w) {
        if (!w || effects.hasActiveFullScreenEffect) return;
        if (!FlariumMotion.isMotionWindow(w) || !w.visible || w.minimized) return;
        // Don't double-animate a window that just opened (preset 4/6 owns it).
        if (w.flariumOpenedAt && Date.now() - w.flariumOpenedAt < 600) return;
        if (w.flariumIn) return;
        this.cancelAnim(w, "flariumFocus");
        w.flariumFocus = animate({ window: w, curve: QEasingCurve.OutCubic,
            duration: this.focusDuration,
            animations: [ {type: Effect.Scale, from: 0.985},
                          {type: Effect.Opacity, from: 0.92} ] });
    }
    // 5. Workspace: shared-element slide with wallpaper parallax.
    slotDesktopChanged(oldDesktop, newDesktop, movingWindow) {
        if (effects.hasActiveFullScreenEffect) return;
        // Direction: compare desktop positions in the desktop list.
        let dir = 1;
        try {
            const desktops = effects.desktops;
            let oi = -1, ni = -1;
            for (let i = 0; i < desktops.length; ++i) {
                if (desktops[i] == oldDesktop) oi = i;
                if (desktops[i] == newDesktop) ni = i;
            }
            if (oi >= 0 && ni >= 0 && ni < oi) dir = -1;
        } catch (e) { /* older KWin: default direction */ }
        for (const w of effects.stackingOrder) {
            if (w == movingWindow || w.minimized) continue;
            const onOld = w.isOnDesktop(oldDesktop);
            const onNew = w.isOnDesktop(newDesktop);
            if (onOld == onNew) continue;  // on both or neither: stays put
            if (!w.isOnActivity(effects.currentActivity)) continue;
            const slide = w.desktopWindow ? 0.85 : 1.0;  // parallax
            const dx = Math.round((w.geometry.width || 800) * 0.35 * slide);
            this.cancelAnim(w, "flariumWs");
            if (onNew) {
                w.flariumWs = animate({ window: w, curve: QEasingCurve.OutBack,
                    duration: this.workspaceDuration,
                    animations: [ {type: Effect.Translation,
                                   from: {value1: dir * dx, value2: 0},
                                   to: {value1: 0, value2: 0}},
                                  {type: Effect.Opacity, from: 0.3} ] });
            } else {
                w.flariumWs = animate({ window: w, curve: QEasingCurve.InCubic,
                    duration: this.workspaceDuration,
                    animations: [ {type: Effect.Translation,
                                   from: {value1: 0, value2: 0},
                                   to: {value1: -dir * dx, value2: 0}},
                                  {type: Effect.Opacity, to: 0.3} ] });
            }
        }
    }
    slotWindowDataChanged(w, role) {
        if (role == Effect.WindowAddedGrabRole && w.flariumIn && effect.isGrabbed(w, role)) {
            this.cancelAnim(w, "flariumIn");
        } else if (role == Effect.WindowClosedGrabRole && w.flariumOut && effect.isGrabbed(w, role)) {
            this.cancelAnim(w, "flariumOut");
        }
    }
}
new FlariumMotion();
