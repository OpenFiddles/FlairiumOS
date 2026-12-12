// SPDX-FileCopyrightText: 2022 Devin Lin <espidev@gmail.com>
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Flarium override (2026-12-12): notifications sit on a solid OpenFiddles
// ink shade panel (rounded, ember grab-pill accent) instead of
// floating translucent cards over the wallpaper. The cards
// themselves are MobileShell.NotificationsWidget / NotificationCard
// from the private mobileshell QML module (not this shell package);
// they derive from Kirigami.Theme background/highlight at ~0.85
// alpha, so over this opaque ink panel with the Flarium colour
// scheme they read as solid ink cards with ember accents. No blur.

import QtQuick
import QtQuick.Layouts

import org.kde.plasma.private.mobileshell as MobileShell
import org.kde.kirigami as Kirigami

import org.kde.notificationmanager as NotificationManager

Loader {
    id: root
    required property var lockScreenState

    property var notificationsModel: []
    property var notificationSettings: NotificationManager.Settings {}

    property real leftMargin: 0
    property real rightMargin: 0
    property real topMargin: 0
    property real bottomMargin: 0
    readonly property bool notificationsShown: item && item.notificationsList.hasNotifications

    property var notificationsList: item ? item.notificationsList : null

    signal passwordRequested()

    // perform delayed loading of notifications
    active: false
    Timer {
        interval: 500
        running: true
        onTriggered: root.active = true
    }

    Connections {
        target: lockScreenState

        function onUnlockSucceeded() {
            // run pending action if successfully unlocked
            if (notificationsList.requestNotificationAction) {
                notificationsList.runPendingAction();
                notificationsList.requestNotificationAction = false;
            }
        }

        function onUnlockFailed() {
            notificationsList.requestNotificationAction = false;
        }
    }

    sourceComponent: Item {
        clip: true

        property alias notificationsList: notificationsList

        Item {
            anchors.fill: parent
            anchors.topMargin: root.topMargin
            anchors.bottomMargin: root.bottomMargin
            anchors.leftMargin: root.leftMargin
            anchors.rightMargin: root.rightMargin

            Kirigami.Theme.colorSet: Kirigami.Theme.Window
            Kirigami.Theme.inherit: false

            // Solid ink shade panel behind the cards.
            Rectangle {
                id: shadePanel
                anchors.fill: parent
                anchors.leftMargin: Kirigami.Units.gridUnit
                anchors.rightMargin: Kirigami.Units.gridUnit
                visible: root.notificationsShown
                color: "#0f2b3d" // solid OpenFiddles ink, always (no glass)
                radius: Kirigami.Units.gridUnit
                border.width: 1
                border.color: "#1d4a66" // raised-ink edge

                // Ember grab-pill accent, Android-shade style.
                Rectangle {
                    anchors.top: parent.top
                    anchors.topMargin: Kirigami.Units.smallSpacing
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Kirigami.Units.gridUnit * 2.5
                    height: 4
                    radius: height / 2
                    color: "#f2762e" // Flarium ember
                }
            }

            MobileShell.NotificationsWidget {
                id: notificationsList
                anchors.fill: parent
                anchors.leftMargin: Kirigami.Units.gridUnit + Kirigami.Units.largeSpacing
                anchors.rightMargin: Kirigami.Units.gridUnit + Kirigami.Units.largeSpacing
                anchors.topMargin: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
                anchors.bottomMargin: Kirigami.Units.largeSpacing

                historyModelType: MobileShell.NotificationsModelType.WatchedNotificationsModel
                actionsRequireUnlock: true
                historyModel: root.notificationsModel
                notificationSettings: root.notificationSettings
                inLockscreen: true

                property bool requestNotificationAction: false

                onUnlockRequested: {
                    requestNotificationAction = true;
                    root.passwordRequested();
                }
            }
        }
    }
}
