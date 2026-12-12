// SPDX-FileCopyrightText: 2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles styling only -- ink #0f2b3d,
// sky #a9ddf5, fiery #f2762e, cream #fff7ed; no liquid glass, translucency or blur.
// Logic, models and gestures are stock Folio, unchanged. This package
// shadows the stock copy from /usr/local/share/plasma/plasmoids; no fork.

import QtQuick
import QtQuick.Layouts

import org.kde.private.mobile.homescreen.folio 1.0 as Folio
import org.kde.kirigami 2.10 as Kirigami

import "./delegate"

Item {
    id: root
    property Folio.HomeScreen folio

    width: folio.HomeScreenState.pageCellWidth
    height: folio.HomeScreenState.pageCellHeight

    // we need to simulate the position of the icon if it is placed at this spot
    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // icon position placement
        Rectangle {
            id: loader
            color: "#14364e"
            border.color: "#a9ddf5"
            border.width: 1
            radius: width * 0.24

            Layout.alignment: Qt.AlignHCenter | Qt.AlignBottom
            Layout.minimumWidth: folio.FolioSettings.delegateIconSize
            Layout.minimumHeight: folio.FolioSettings.delegateIconSize
            Layout.preferredHeight: Layout.minimumHeight
        }

        // simulate a delegate's label for positioning purposes
        DelegateLabel {
            id: label
            opacity: 0
            Layout.fillWidth: true
            Layout.preferredHeight: folio.HomeScreenState.pageDelegateLabelHeight
            Layout.topMargin: folio.HomeScreenState.pageDelegateLabelSpacing
        }
    }
}
