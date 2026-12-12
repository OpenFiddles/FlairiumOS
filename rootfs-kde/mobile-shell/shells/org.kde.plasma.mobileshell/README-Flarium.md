# Flarium override: org.kde.plasma.mobileshell (shell package)

Full shadow copy of Alpine's stock Plasma Mobile shell package
(`base/kde-rootfs/usr/share/plasma/shells/org.kde.plasma.mobileshell`),
copied 2026-12-12. Upstream SPDX/GPL headers and `metadata.json`
(Id `org.kde.plasma.mobileshell`, GPLv2+) are kept as-is; this is
not a Plasma fork. Install to `/usr/local/share/plasma/shells/` so
it shadows `/usr/share/plasma/shells/` (same pattern as the
`mobile-shell/plasmoids` overrides; `scripts/kde-boot.sh` and
`scripts/disk-image.sh` copy `rootfs-kde/mobile-shell/shells` there).

## What changed (lockscreen + shade only, chunk B)

Solid Ember, iOS/Android-close, no blur/liquid glass. Palette from
`rootfs-kde/color-schemes/Flarium.colors`: ink `#0f2b3d`, deepest
ink `#0f2b3d`, raised ink `#14364e`, ember `#f2762e`, light ember
`#ffb27a`, cream `#fff7ed`, muted `#b9d2e0`.

- `contents/lockscreen/Clock.qml` — date (light ember) above big
  84pt cream time; text drop-shadow blur removed.
- `contents/lockscreen/LockScreenContent.qml` — clock high,
  notifications below, bottom room for the swipe-up pill.
- `contents/lockscreen/NotificationsComponent.qml` — notifications
  on a solid ink rounded shade panel with ember grab-pill. Cards
  themselves are `MobileShell.NotificationsWidget`/`NotificationCard`
  from the private mobileshell QML module, not this package; they
  use Kirigami theme background/highlight at ~0.85 alpha, so over
  the opaque panel + Flarium scheme they read solid ink/ember.
- `contents/lockscreen/HeaderComponent.qml` — lockscreen status
  bar opaque ink + ember underline, no drop shadow; solid ink
  scrim behind the quick-settings/notifications action drawer.
  Drawer/tiles are `MobileShell.ActionDrawer` (private module);
  enabled tile = ember highlight tint, disabled = ink, via scheme.
- `contents/lockscreen/WallpaperBlur.qml` — blur disabled.
- `contents/lockscreen/LockScreen.qml` — wallpaper-blur loader
  never activated; keypad backdrop solid ink (was translucent
  black over blurred wallpaper).
- `contents/lockscreen/BottomIconIndicator.qml` — "Swipe up to
  unlock" + cream home-indicator pill with ember tick (fingerprint
  icon kept on fingerprint devices).
- `contents/lockscreen/PasswordBar.qml` — solid raised-ink PIN
  pill, ember edge, cream dots (was translucent white).
- `contents/lockscreen/Keypad.qml` — solid raised-ink round keys,
  ember on press, cream numerals; backspace/enter bare.

Everything else (`contents/views`, `contents/applet`,
`contents/configuration`, `contents/layout.js`, `contents/defaults`,
updates, `FlickContainer.qml`, `LockScreenState.qml`) is byte-for-byte
stock at copy time.

## Quick-settings tile order / enabled set (research, 2026-12-12)

Not in `shellsettingsplugin` (that only has status-bar/drawer-mode
keys). It is in `quicksettingsplugin`
(`usr/lib/qt6/qml/org/kde/plasma/private/mobileshell/quicksettingsplugin/libquicksettingsplugin.so`,
`QuickSettingsConfig`/`SavedQuickSettings`): KConfig file
`plasmamobilerc`, group `[QuickSettings]`, string-list keys
`enabledQuickSettings` and `disabledQuickSettings` (tile plugin
Ids, list order = tile order). Seed example for `flarium-mobile`:

```ini
[QuickSettings]
enabledQuickSettings=org.kde.plasma.quicksetting.wifi,org.kde.plasma.quicksetting.bluetooth,org.kde.plasma.quicksetting.flashlight,org.kde.plasma.quicksetting.screenrotation,org.kde.plasma.quicksetting.donotdisturb,org.kde.plasma.quicksetting.nightcolor,org.kde.plasma.quicksetting.audio,org.kde.plasma.quicksetting.battery,org.kde.plasma.quicksetting.screenshot,org.kde.plasma.quicksetting.settingsapp,org.kde.plasma.quicksetting.powermenu
disabledQuickSettings=org.kde.plasma.quicksetting.mobiledata,org.kde.plasma.quicksetting.airplanemode,org.kde.plasma.quicksetting.record,org.kde.plasma.quicksetting.caffeine,org.kde.plasma.quicksetting.keyboardtoggle,org.kde.plasma.quicksetting.hotspot
```

Baked-in default enabled order found in the plugin (UTF-16 strings,
in file order): wifi, mobiledata, bluetooth, flashlight,
screenrotation, settingsapp, airplanemode, audio, battery, record,
nightcolor, screenshot, powermenu, donotdisturb, caffeine,
keyboardtoggle, hotspot (all `org.kde.plasma.quicksetting.*`).
`org.kde.plasma.quicksettings.docked` exists as a package but is not
in that default list. Unverified on a running shell: exact
KConfig list separator behaviour (comma, standard) and whether a
tile missing from both lists falls back to enabled or disabled —
seed both lists completely, as above, to be safe.
