// SPDX-FileCopyrightText: 2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles styling only -- ink #0f2b3d,
// sky #a9ddf5, fiery #f2762e, cream #fff7ed; no liquid glass, translucency or blur.
// Logic, models and gestures are stock Folio, unchanged. This package
// shadows the stock copy from /usr/local/share/plasma/plasmoids; no fork.

import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import QtQuick.Effects

import org.kde.kirigami 2.20 as Kirigami

import org.kde.private.mobile.homescreen.folio 1.0 as Folio

// Flarium: every app icon sits on a solid rounded-square Ember
// backplate (Android/iOS tile), inset so mixed icon styles read as
// one uniform grid. Same interface as stock (folio + source).
Item {
    id: root
    property Folio.HomeScreen folio
    property alias source: icon.source

    height: folio ? folio.FolioSettings.delegateIconSize : Kirigami.Units.iconSizes.large
    width: folio ? folio.FolioSettings.delegateIconSize : Kirigami.Units.iconSizes.large

    Rectangle {
        anchors.fill: parent
        radius: width * 0.24
        color: "#14364e"
        border.color: "#1d4a66"
        border.width: 1
    }

    Kirigami.Icon {
        id: icon
        anchors.fill: parent
        anchors.margins: Math.round(root.width * 0.12)
        roundToIconSize: false
        animated: false
    }
}
