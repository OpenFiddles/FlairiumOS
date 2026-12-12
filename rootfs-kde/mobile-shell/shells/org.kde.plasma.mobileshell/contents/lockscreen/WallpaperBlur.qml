/*
 * SPDX-FileCopyrightText: 2021-2022 Devin Lin <devin@kde.org>
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Flarium override (2026-12-12): blur OFF. Solid Ember, no liquid
 * glass / frosted wallpaper (Alyshia). Kept as a MultiEffect so
 * LockScreen.qml's source/opacity bindings still work unchanged if
 * the loader is ever re-enabled; LockScreen.qml currently does not
 * load it at all and darkens to solid ink behind the keypad instead.
 */

import QtQuick
import QtQuick.Effects

MultiEffect {
    autoPaddingEnabled: false
    blurEnabled: false
    blurMax: 0
    blur: 0.0
}
