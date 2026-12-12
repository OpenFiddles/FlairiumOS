// SPDX-FileCopyrightText: 2021-2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles bar (no glass) plus an
// iOS-style home-indicator pill in place of the middle home icon:
//   tap pill / swipe up from pill  -> Home (openHomeScreen, stock path)
//   swipe up + hold, or long-press -> Recents (triggerTaskSwitcher,
//                                     same stock path as the left button)
//   swipe down / sideways          -> cancel, nothing fires
// Why hand-rolled: stock's real bottom-edge gesture lives in the KWin
// mobiletaskswitcher effect and is bound gestureEnabled:
// !navigationPanelEnabled, so it is OFF while this bar is shown (seeded
// on in flarium-mobile). The pill gesture therefore starts on the bar
// itself; it cannot track a finger that starts in the app above the bar.
// Recents cards themselves are that KWin effect's QML, not this
// plasmoid's -- not reachable from here. See /tmp/recents-findings.md
// from the investigation; summary in the commit that lands this.

import QtQuick
import QtQuick.Layouts
import QtQuick.Window

import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.workspace.keyboardlayout as Keyboards

import org.kde.plasma.private.mobileshell as MobileShell
import org.kde.plasma.private.mobileshell.state as MobileShellState
import org.kde.taskmanager as TaskManager
import org.kde.plasma.private.mobileshell.windowplugin as WindowPlugin
import org.kde.plasma.private.mobileshell.shellsettingsplugin as ShellSettings

import org.kde.kirigami as Kirigami

MobileShell.NavigationPanel {
    id: root
    required property bool opaqueBar
    required property var navbarState

    // background is:
    // - opaque if an app is shown or vkbd is shown
    // - translucent if the task switcher is open
    // - transparent if on the homescreen
    backgroundColor: "#0f2b3d" // solid OpenFiddles ink (Flarium override)
    foregroundColorGroup: Kirigami.Theme.Complementary
    shadow: false // flat, no glass/shadow decoration

    TaskManager.VirtualDesktopInfo {
        id: virtualDesktopInfo
    }

    TaskManager.ActivityInfo {
        id: activityInfo
    }

    TaskManager.TasksModel {
        id: tasksModel
        filterByVirtualDesktop: true
        filterByActivity: true
        filterNotMaximized: false
        filterByScreen: true
        filterHidden: true

        virtualDesktop: virtualDesktopInfo.currentDesktop
        activity: activityInfo.currentActivity

        groupMode: TaskManager.TasksModel.GroupDisabled
    }

    // ~~~~
    // navigation panel actions

    // toggle task switcher button
    leftAction: MobileShell.NavigationPanelAction {
        id: taskSwitcherAction

        enabled: true
        iconSource: "mobile-task-switcher"
        iconSizeFactor: 0.75

        onTriggered: {
            Plasmoid.triggerTaskSwitcher();
        }
    }

    // home action: no icon button any more -- the pill below is the
    // home affordance and fires this same action. The hidden middle
    // button keeps its geometry in NavigationPanel.qml, so the left /
    // right buttons stay anchored exactly where stock puts them.
    // (Set visible: true to bring the flarium-ember home icon back.)
    middleAction: MobileShell.NavigationPanelAction {
        id: homeAction

        visible: false
        enabled: true
        iconSource: "flarium-ember" // our home button
        iconSizeFactor: 1

        onTriggered: {
            MobileShellState.ShellDBusClient.openHomeScreen();
        }
    }

    // close app/keyboard button
    rightAction: MobileShell.NavigationPanelAction {
        id: closeAppAction

        enabled: Keyboards.KWinVirtualKeyboard.active || WindowPlugin.WindowUtil.hasCloseableActiveWindow
        iconSource: Keyboards.KWinVirtualKeyboard.active ? "go-down-symbolic" : "mobile-close-app"
        // mobile-close-app (from plasma-frameworks) seems to have fewer margins than icons from breeze-icons
        iconSizeFactor: Keyboards.KWinVirtualKeyboard.active ? 1 : 0.75

        onTriggered: {
            if (Keyboards.KWinVirtualKeyboard.active) {
                // close keyboard if it is open
                Keyboards.KWinVirtualKeyboard.active = false;
            } else if (WindowPlugin.WindowUtil.hasCloseableActiveWindow) {
                // if task switcher is closed, but there is an active window
                if (tasksModel.activeTask !== 0) {
                    tasksModel.requestClose(tasksModel.activeTask);
                }
            }
        }
    }

    leftCornerAction: MobileShell.NavigationPanelAction {
        id: rotationAction
        visible: Plasmoid.showRotationButton
        enabled: true
        iconSource: "rotation-allowed-symbolic"
        iconSizeFactor: 0.75

        onTriggered: {
            Plasmoid.rotateToSuggestedRotation();
        }
    }

    rightCornerAction: MobileShell.NavigationPanelAction {
        id: keyboardToggleAction
        visible: ShellSettings.Settings.alwaysShowKeyboardToggleOnNavigationPanel ||
                 (Keyboards.KWinVirtualKeyboard.available && !Keyboards.KWinVirtualKeyboard.activeClientSupportsTextInput)
        enabled: true
        iconSource: "input-keyboard-virtual-symbolic"
        iconSizeFactor: 0.75

        onTriggered: {
            if (Keyboards.KWinVirtualKeyboard.active) {
                Keyboards.KWinVirtualKeyboard.active = false;
            } else {
                Keyboards.KWinVirtualKeyboard.forceActivate();
            }
        }
    }

    // ~~~~
    // home-indicator pill + gesture (Flarium)
    //
    // The touch area is exactly the hidden middle button's footprint
    // (NavigationPanel.qml: buttonLength = min(gridUnit*8,
    // length*0.7/3)), so it never steals taps from the recents /
    // close buttons beside it. MouseArea keeps the grab once pressed,
    // so the swipe can travel up out of the bar into the app area.
    // Children added here render above NavigationPanel's icons item.
    MobileShell.HapticsEffect {
        id: pillHaptics
    }

    MouseArea {
        id: pillArea
        z: 10
        cursorShape: Qt.PointingHandCursor
        preventStealing: true
        pressAndHoldInterval: 550

        Accessible.role: Accessible.Button
        Accessible.name: i18n("Home")
        Accessible.description: i18n("Tap or swipe up for Home. Swipe up and hold, or long-press, for Recents.")

        // middle-button footprint, centred (see above)
        width: root.isVertical ? root.width
                               : Math.min(Kirigami.Units.gridUnit * 8, root.width * 0.7 / 3)
        height: root.isVertical ? Math.min(Kirigami.Units.gridUnit * 8, root.height * 0.7 / 3)
                                : root.height
        x: (root.width - width) / 2
        y: (root.height - height) / 2

        property real startX: 0
        property real startY: 0
        // inward travel: up in portrait, left (toward screen centre)
        // when the bar is on the right edge in landscape
        property real progress: 0
        property real armProgress: 0
        property bool armed: false // past swipe threshold, hold timer running
        property bool fired: false
        property bool cancelled: false
        readonly property real swipeThreshold: Kirigami.Units.gridUnit * 1.1

        function fireHome() {
            fired = true;
            pillHaptics.buttonVibrate();
            homeAction.triggered();
        }

        function fireRecents() {
            fired = true;
            armed = false;
            pillHaptics.buttonVibrate();
            taskSwitcherAction.triggered();
        }

        // swipe-up-and-pause: fires Recents while the finger is still
        // down. Travelling further up restarts the timer (see
        // onPositionChanged), so a slow continuous swipe-up still
        // lands on Home when released; only pausing opens Recents.
        Timer {
            id: holdTimer
            interval: 380
            onTriggered: {
                if (pillArea.pressed && !pillArea.fired && !pillArea.cancelled
                        && pillArea.progress >= pillArea.swipeThreshold * 0.6) {
                    pillArea.fireRecents();
                }
            }
        }

        onPressed: (mouse) => {
            startX = mouse.x;
            startY = mouse.y;
            progress = 0;
            armProgress = 0;
            armed = false;
            fired = false;
            cancelled = false;
        }

        onPositionChanged: (mouse) => {
            if (!pressed || fired) {
                return;
            }
            progress = root.isVertical ? (startX - mouse.x) : (startY - mouse.y);
            const sideways = root.isVertical ? (mouse.y - startY) : (mouse.x - startX);

            if (progress < -swipeThreshold
                    || (Math.abs(sideways) > Kirigami.Units.gridUnit * 2
                        && progress < swipeThreshold)) {
                // swipe down / sideways: back out, fire nothing
                cancelled = true;
                armed = false;
                holdTimer.stop();
            } else if (progress >= swipeThreshold) {
                if (!armed) {
                    armed = true;
                    armProgress = progress;
                    holdTimer.restart();
                } else if (progress > armProgress + Kirigami.Units.gridUnit * 0.75) {
                    // still travelling up, not pausing: re-arm
                    armProgress = progress;
                    holdTimer.restart();
                }
            } else if (armed && progress < swipeThreshold * 0.6) {
                armed = false;
                holdTimer.stop();
            }
        }

        // stationary long-press is the other Recents affordance
        onPressAndHold: {
            if (!fired && !cancelled && progress < swipeThreshold) {
                holdTimer.stop();
                fireRecents();
            }
        }

        onReleased: {
            holdTimer.stop();
            if (!fired && !cancelled) {
                fireHome(); // tap and swipe-up both go Home
            }
            armed = false;
            progress = 0;
        }

        onCanceled: {
            holdTimer.stop();
            armed = false;
            progress = 0;
        }

        // the pill itself: solid cream on Ember ink, ember while
        // pressed, ember-light + slightly wider once Recents is armed.
        // No translucency, no blur, no shadow.
        Rectangle {
            id: pill
            radius: Math.min(width, height) / 2
            color: pillArea.armed ? "#ffb27a"
                 : pillArea.pressed ? "#a9ddf5"
                 : "#fff7ed"
            Behavior on color {
                ColorAnimation { duration: Kirigami.Units.shortDuration }
            }

            property real longSide: Math.min(
                (root.isVertical ? pillArea.height : pillArea.width)
                    - Kirigami.Units.smallSpacing * 2,
                Kirigami.Units.gridUnit * 7.5) * (pillArea.armed ? 1.12 : 1)
            readonly property real shortSide: Math.max(4, Math.round(Kirigami.Units.gridUnit * 0.28))
            Behavior on longSide {
                NumberAnimation { duration: Kirigami.Units.shortDuration; easing.type: Easing.OutExpo }
            }

            width: root.isVertical ? shortSide : longSide
            height: root.isVertical ? longSide : shortSide
            // near the outer edge (bottom in portrait, right in
            // landscape), centred along the bar
            x: root.isVertical ? pillArea.width - width - Kirigami.Units.smallSpacing
                               : (pillArea.width - width) / 2
            y: root.isVertical ? (pillArea.height - height) / 2
                               : pillArea.height - height - Kirigami.Units.smallSpacing

            // pill follows the finger inward a little, then settles back
            transform: Translate {
                readonly property real follow: pillArea.pressed && !pillArea.fired
                    ? -Math.min(Math.max(pillArea.progress, 0), Kirigami.Units.gridUnit * 1.5) * 0.45
                    : 0
                x: root.isVertical ? follow : 0
                y: root.isVertical ? 0 : follow
                Behavior on x {
                    NumberAnimation { duration: Kirigami.Units.shortDuration; easing.type: Easing.OutExpo }
                }
                Behavior on y {
                    NumberAnimation { duration: Kirigami.Units.shortDuration; easing.type: Easing.OutExpo }
                }
            }
        }
    }
}
