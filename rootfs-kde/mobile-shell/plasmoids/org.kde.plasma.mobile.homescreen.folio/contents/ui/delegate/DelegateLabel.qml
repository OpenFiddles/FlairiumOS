// SPDX-FileCopyrightText: 2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles styling only -- ink #0f2b3d,
// sky #a9ddf5, fiery #f2762e, cream #fff7ed; no liquid glass, translucency or blur.
// Logic, models and gestures are stock Folio, unchanged. This package
// shadows the stock copy from /usr/local/share/plasma/plasmoids; no fork.

import QtQuick
import QtQuick.Layouts

import org.kde.kirigami 2.20 as Kirigami

import org.kde.plasma.components 3.0 as PC3
import org.kde.private.mobile.homescreen.folio 1.0 as Folio

PC3.Label {
    id: label
    wrapMode: Text.WordWrap
    maximumLineCount: 2
    horizontalAlignment: Text.AlignHCenter
    verticalAlignment: Text.AlignTop
    elide: Text.ElideRight

    font.pointSize: Kirigami.Theme.defaultFont.pointSize * 0.85
    font.weight: Font.DemiBold
}
