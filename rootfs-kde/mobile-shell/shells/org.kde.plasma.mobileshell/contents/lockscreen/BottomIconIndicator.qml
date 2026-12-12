// SPDX-FileCopyrightText: 2023-2024 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Flarium override (2026-12-12): iOS/Android-close swipe-up hint --
// "Swipe up to unlock" over a solid cream home-indicator pill with an
// ember centre tick, instead of the stock small arrow-up icon.
// Fingerprint devices keep the stock fingerprint icon.

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import org.kde.kirigami 2.20 as Kirigami
import org.kde.plasma.components 3.0 as PC3

Loader {
    id: root
    asynchronous: true

    property var lockScreenState

    sourceComponent: {
        if (lockScreenState.isFingerprintSupported) {
            return fingerprintIcon;
        } else {
            return swipeUpHint;
        }
    }

    Component {
        id: swipeUpHint

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            PC3.Label {
                Layout.alignment: Qt.AlignHCenter
                text: i18nd("plasma_shell_org.kde.plasma.mobileshell", "Swipe up to unlock")
                color: "#fff7ed" // Flarium cream
                font.pointSize: 11
                font.weight: Font.DemiBold
            }

            // Home-indicator pill (solid, no glass).
            Rectangle {
                Layout.alignment: Qt.AlignHCenter
                implicitWidth: Kirigami.Units.gridUnit * 7
                implicitHeight: 5
                radius: height / 2
                color: "#fff7ed"

                Rectangle {
                    anchors.centerIn: parent
                    width: Kirigami.Units.gridUnit * 1.5
                    height: parent.height
                    radius: height / 2
                    color: "#f2762e" // Flarium ember tick
                }
            }
        }
    }

    Component {
        id: fingerprintIcon

        Kirigami.Icon {
            source: 'fingerprint-symbolic'
            implicitWidth: Kirigami.Units.iconSizes.medium
            implicitHeight: Kirigami.Units.iconSizes.medium

            Kirigami.Theme.colorSet: Kirigami.Theme.Complementary

            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: Kirigami.Units.gridUnit * 2 + flickable.position * 0.5
        }
    }
}
