// Flarium: a phone shell, not a desktop. Apps open using the whole workspace
// with no title bar -- maximised rather than full screen, so the navigation bar
// at the bottom stays visible the way Android's does.
function flariumApply(win) {
    if (!win || !win.normalWindow) {
        return;
    }
    try {
        if (!win.maximize) {
            win.setMaximize(true, true);
        }
        win.noBorder = true;
    } catch (e) {
        // Window vanished between the signal and this call, or this KWin build
        // spells the call differently; fall back to full screen.
        try {
            win.fullScreen = true;
            win.noBorder = true;
        } catch (e2) {
        }
    }
}

try {
    workspace.windowAdded.connect(flariumApply);
    workspace.windowActivated.connect(flariumApply);
    var flariumExisting = workspace.windowList();
    for (var i = 0; i < flariumExisting.length; i++) {
        flariumApply(flariumExisting[i]);
    }
} catch (e) {
    // Keep the session alive even if this KWin build's script API differs.
}
