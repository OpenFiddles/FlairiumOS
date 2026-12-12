// SPDX-FileCopyrightText: 2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles styling only -- ink #0f2b3d,
// sky #a9ddf5, fiery #f2762e, cream #fff7ed; no liquid glass, translucency or blur.
// Logic, models and gestures are stock Folio, unchanged. This package
// shadows the stock copy from /usr/local/share/plasma/plasmoids; no fork.

import QtQuick
import QtQuick.Effects

// Flarium: solid OpenFiddles surfaces need no drop-shadow blur; the
// backplate/dock borders carry the separation instead. Keeping the
// component (same API) so every stock call site stays untouched.
MultiEffect {
    shadowEnabled: false
    blurMax: 0
    shadowOpacity: 0
}
