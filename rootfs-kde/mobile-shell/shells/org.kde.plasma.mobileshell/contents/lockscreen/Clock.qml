/*
 * SPDX-FileCopyrightText: 2019 Nicolas Fella <nicolas.fella@gmx.de>
 * SPDX-FileCopyrightText: 2020-2024 Devin Lin <devin@kde.org>
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Flarium override (2026-12-12): iOS/Android-close solid OpenFiddles lock
 * clock -- date above a big time, cream on the wallpaper, light-ember
 * date, no text drop-shadow blur (Alyshia: no liquid glass / blur).
 * Colours are the Flarium colour scheme (rootfs-kde/color-schemes).
 * Installed to /usr/local/share/plasma/shells so this package shadows
 * Alpine's stock org.kde.plasma.mobileshell; no Plasma fork.
 */

import QtQuick 2.15
import QtQuick.Layouts 1.15
import QtQuick.Controls 2.15

import org.kde.kirigami 2.20 as Kirigami
import org.kde.plasma.plasma5support 2.0 as P5Support
import org.kde.plasma.components 3.0 as PC3
import org.kde.plasma.private.mobileshell as MobileShell

Item {
    id: root
    implicitHeight: clockColumn.implicitHeight
    implicitWidth: clockColumn.implicitWidth

    property int layoutAlignment

    P5Support.DataSource {
        id: timeSource
        engine: "time"
        connectedSources: ["Local"]
        interval: 60000
        intervalAlignment: P5Support.Types.AlignToMinute
    }

    ColumnLayout {
        id: clockColumn
        spacing: Kirigami.Units.smallSpacing

        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right

        // Date first, like iOS/Android lock screens.
        PC3.Label {
            text: Qt.formatDate(timeSource.data["Local"]["DateTime"], "dddd, MMMM d")
            color: "#ffb27a" // Flarium light ember

            Layout.alignment: root.layoutAlignment
            font.weight: Font.DemiBold
            font.pointSize: 15
        }
        PC3.Label {
            text: {
                let timeText = Qt.formatTime(timeSource.data["Local"]["DateTime"], MobileShell.ShellUtil.isSystem24HourFormat ? "h:mm" : "h:mm ap");

                // Remove am/pm in 12-hour time to avoid excessive length
                if (!MobileShell.ShellUtil.isSystem24HourFormat) {
                    timeText = timeText.substring(0, timeText.length - 3);
                }
                return timeText;
            }

            color: "#fff7ed" // Flarium cream

            renderType: Text.NativeRendering

            Layout.alignment: root.layoutAlignment
            Layout.topMargin: -Kirigami.Units.smallSpacing
            font.weight: Font.Medium
            font.pointSize: 84
            font.letterSpacing: -1.5
        }
    }
}
