// Flair Shot 0.2.0 -- camera viewfinder face: mode dial, shutter, filmstrip,
// plus a redact stage that pixelates drawn boxes into a new -redacted.png.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root
    preferredRepresentation: fullRepresentation
    implicitWidth: 900
    implicitHeight: 600
    // plasmawindowed takes the window minimum size from the Layout
    // attached properties; without these the window opens at the tiny
    // 160x160 fallback and clips the app UI.
    Layout.minimumWidth: 900
    Layout.minimumHeight: 600

    property var appData: @FLARIUM_DATA@
    property string mode: "full"
    property int delaySecs: 3
    property int stage: 0
    property int selectedShot: 0
    property var boxes: []
    property int boxW: 0
    property int boxH: 0
    property string sheetCols: "2"
    property string sheetCell: "320"
    property string sheetPath: ""
    property var sheetMap: []
    property int sheetToken: 0
    property bool dragging: false
    property int dragX0: 0
    property int dragY0: 0
    property int dragX1: 0
    property int dragY1: 0
    property bool busy: false
    property bool discardArmed: false
    property bool statusOk: true
    property string statusText: ""

    readonly property real fitScale: (root.boxW > 0 && root.boxH > 0
                                      && redactStage.width > 0 && redactStage.height > 0)
        ? Math.min(redactStage.width / root.boxW, redactStage.height / root.boxH) : 1
    readonly property real fitW: root.boxW * root.fitScale
    readonly property real fitH: root.boxH * root.fitScale
    readonly property real fitX: (redactStage.width - root.fitW) / 2
    readonly property real fitY: (redactStage.height - root.fitH) / 2

    function setStatus(ok, text) {
        root.statusOk = ok
        root.statusText = text
    }

    function clampInt(v, lo, hi) {
        return Math.max(lo, Math.min(hi, Math.round(v)))
    }

    function currentPath() {
        var shots = root.appData.shots || []
        if (root.selectedShot < 0 || root.selectedShot >= shots.length) return ""
        return shots[root.selectedShot].path || ""
    }

    function currentName() {
        var shots = root.appData.shots || []
        if (root.selectedShot < 0 || root.selectedShot >= shots.length) return ""
        return shots[root.selectedShot].name || ""
    }

    function openRedact() {
        if (root.currentPath() === "") {
            root.setStatus(false, "Pick a shot from the filmstrip first.")
            return
        }
        root.boxes = []
        root.boxW = 0
        root.boxH = 0
        root.dragging = false
        root.stage = 1
        root.setStatus(true, "Drag a box on the shot. Add as many boxes as you need.")
    }

    function openSheet() {
        if (root.busy) return
        var shots = root.appData.shots || []
        if (shots.length < 2) {
            root.setStatus(false, "Pick at least two shots from the filmstrip first.")
            return
        }
        root.sheetCols = String(Math.ceil(Math.sqrt(shots.length)))
        root.sheetCell = "320"
        root.sheetPath = ""
        root.sheetMap = []
        root.stage = 2
        root.setStatus(true, "Building sheet from " + shots.length + " shots...")
        root.buildSheet()
    }

    function buildSheet() {
        if (root.busy) return
        var shots = root.appData.shots || []
        if (shots.length < 2) {
            root.setStatus(false, "Pick at least two shots from the filmstrip first.")
            return
        }
        var whole = /^[0-9]+$/
        var ct = root.sheetCols
        var st = root.sheetCell
        if (!whole.test(ct)) {
            root.setStatus(false, "flarium-shot: --cols must be a whole number, not " + ct)
            return
        }
        var cols = parseInt(ct, 10)
        if (cols < 1 || cols > shots.length) {
            root.setStatus(false, "flarium-shot: --cols must be 1-" + shots.length + ", not " + cols)
            return
        }
        if (!whole.test(st)) {
            root.setStatus(false, "flarium-shot: --cell must be a whole number, not " + st)
            return
        }
        var cell = parseInt(st, 10)
        if (cell < 16 || cell > 1024) {
            root.setStatus(false, "flarium-shot: --cell must be 16-1024 px, not " + cell)
            return
        }
        var port = root.appData.bridgePort
        if (!port) {
            root.setStatus(false, "Shot backend is not available.")
            return
        }
        var inputs = []
        for (var i = 0; i < shots.length; i++) inputs.push(shots[i].path)
        root.busy = true
        root.setStatus(true, "Working: building sheet from " + shots.length + " shots...")
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.busy = false
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.setStatus(!!r.ok, r.message || (r.ok ? "Done." : "Sheet failed."))
                    if (r.ok) {
                        root.sheetPath = r.output || ""
                        root.sheetMap = r.map || []
                        root.sheetToken = root.sheetToken + 1
                    }
                    root.applyShots(r)
                } catch (e) {
                    root.setStatus(false, "Sheet failed: bad reply from the backend")
                }
            } else {
                root.setStatus(false, "Sheet failed: could not reach the backend (HTTP " + xhr.status + ")")
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "sheet",
            inputs: inputs,
            cols: cols,
            cell: cell
        }))
    }

    function backToCamera() {
        root.stage = 0
        root.dragging = false
        root.discardArmed = false
        root.statusText = ""
    }

    // Discard asks once, then moves the selected shot to the trash
    // through the same backend action as the CLI. Never a hard delete.
    function discardSelected() {
        if (root.busy) return
        var path = root.currentPath()
        var name = root.currentName()
        if (path === "") {
            root.setStatus(false, "Pick a shot from the filmstrip first.")
            return
        }
        if (!root.discardArmed) {
            root.discardArmed = true
            root.setStatus(true, "Press CONFIRM DISCARD to move " + name + " to the trash. BACK or picking another shot cancels.")
            return
        }
        root.discardArmed = false
        var port = root.appData.bridgePort
        if (!port) {
            root.setStatus(false, "Shot backend is not available.")
            return
        }
        root.busy = true
        root.setStatus(true, "Working: moving " + name + " to the trash...")
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.busy = false
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.setStatus(!!r.ok, r.message || (r.ok ? "Shot moved to the trash." : "Discard failed."))
                    root.applyShots(r)
                } catch (e) {
                    root.setStatus(false, "Discard failed: bad reply from the backend")
                }
            } else {
                root.setStatus(false, "Discard failed: could not reach the backend (HTTP " + xhr.status + ")")
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "discard",
            input: path
        }))
    }

    // Clean strips metadata into a new -clean.png beside the selected
    // shot through the same backend action as the CLI. The original
    // is never touched and removed contents are never shown.
    function cleanSelected() {
        if (root.busy) return
        var path = root.currentPath()
        var name = root.currentName()
        if (path === "") {
            root.setStatus(false, "Pick a shot from the filmstrip first.")
            return
        }
        var port = root.appData.bridgePort
        if (!port) {
            root.setStatus(false, "Shot backend is not available.")
            return
        }
        root.busy = true
        root.setStatus(true, "Working: stripping metadata from " + name + " (original untouched)...")
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.busy = false
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.setStatus(!!r.ok, r.message || (r.ok ? "Clean copy saved." : "Clean failed."))
                    root.applyShots(r)
                } catch (e) {
                    root.setStatus(false, "Clean failed: bad reply from the backend")
                }
            } else {
                root.setStatus(false, "Clean failed: could not reach the backend (HTTP " + xhr.status + ")")
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "clean",
            input: path
        }))
    }

    function removeBox(i) {
        var list = root.boxes.slice()
        list.splice(i, 1)
        root.boxes = list
    }

    function applyShots(r) {
        if (!r.shots) return
        var old = root.appData
        root.appData = {
            shots: r.shots,
            dir: r.dir || old.dir,
            bridgePort: old.bridgePort,
            bridgeToken: old.bridgeToken
        }
        if (root.selectedShot >= r.shots.length) root.selectedShot = Math.max(0, r.shots.length - 1)
    }

    // Capture still runs one action and closes the window.
    function send(action, value) {
        var port = root.appData.bridgePort
        if (!port) {
            root.setStatus(false, "Shot backend is not available.")
            return
        }
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    if (r.ok) {
                        Qt.quit()
                    } else {
                        root.setStatus(false, r.message || "Capture failed.")
                    }
                } catch (e) {
                    root.setStatus(false, "Capture failed: bad reply from the backend")
                }
            } else {
                root.setStatus(false, "Capture failed: could not reach the backend (HTTP " + xhr.status + ")")
            }
        }
        if ((value || "full") === "delayed") {
            root.setStatus(true, root.delaySecs === 0
                ? "Capturing now..."
                : "Capturing in " + root.delaySecs + "s - set up your scene!")
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: action,
            mode: value || "full",
            delay: root.delaySecs
        }))
    }

    function pixelate() {
        if (root.busy) return
        if (root.currentPath() === "") {
            root.setStatus(false, "Pick a shot from the filmstrip first.")
            return
        }
        if (root.boxes.length === 0) {
            root.setStatus(false, "Draw at least one box first.")
            return
        }
        var port = root.appData.bridgePort
        if (!port) {
            root.setStatus(false, "Shot backend is not available.")
            return
        }
        root.busy = true
        root.setStatus(true, "Working: pixelating " + root.boxes.length + " box" + (root.boxes.length === 1 ? "" : "es") + "...")
        var list = []
        for (var i = 0; i < root.boxes.length; i++) list.push(root.boxes[i])
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.busy = false
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.setStatus(!!r.ok, r.message || (r.ok ? "Done." : "Redact failed."))
                    root.applyShots(r)
                } catch (e) {
                    root.setStatus(false, "Redact failed: bad reply from the backend")
                }
            } else {
                root.setStatus(false, "Redact failed: could not reach the backend (HTTP " + xhr.status + ")")
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "redact",
            input: root.currentPath(),
            boxes: list
        }))
    }

    fullRepresentation: Rectangle {
        implicitWidth: 900
        implicitHeight: 600
        color: "#0f2b3d"

        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 12

            RowLayout {
                spacing: 12
                Text { text: "Flair Shot"; color: "#ffb27a"; font.pixelSize: 24; font.bold: true }
                Text { text: "saves to " + root.appData.dir; color: "#b9d2e0"; font.pixelSize: 12 }
                Item { Layout.fillWidth: true }
                Text { text: root.stage === 1 ? "REDACT" : root.stage === 2 ? "SHEET" : ("MODE: " + root.mode.toUpperCase()); color: "#a9ddf5"; font.pixelSize: 12; font.bold: true }
            }

            // Status banner: backend result or refusal, in its own words.
            Rectangle {
                visible: root.statusText !== ""
                Layout.fillWidth: true
                height: visible ? 34 : 0
                radius: 6
                color: root.statusOk ? "#173f2f" : "#5a1f1f"
                border.color: root.statusOk ? "#7fd6a0" : "#ff8a7a"
                Text {
                    anchors.fill: parent
                    anchors.margins: 8
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: root.statusText
                    color: root.statusOk ? "#d8ffe6" : "#ffd6cf"
                    font.pixelSize: 12
                }
            }

            // ---- Camera stage ------------------------------------------------
            ColumnLayout {
                visible: root.stage === 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 12

                // Viewfinder.
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: "#081b27"
                    radius: 12
                    border.color: "#a9ddf5"
                    border.width: 2

                    // Corner brackets.
                    Rectangle { x: 16; y: 16; width: 48; height: 4; color: "#ffb27a" }
                    Rectangle { x: 16; y: 16; width: 4; height: 48; color: "#ffb27a" }
                    Rectangle { x: parent.width - 64; y: 16; width: 48; height: 4; color: "#ffb27a" }
                    Rectangle { x: parent.width - 20; y: 16; width: 4; height: 48; color: "#ffb27a" }
                    Rectangle { x: 16; y: parent.height - 20; width: 48; height: 4; color: "#ffb27a" }
                    Rectangle { x: 16; y: parent.height - 64; width: 4; height: 48; color: "#ffb27a" }
                    Rectangle { x: parent.width - 64; y: parent.height - 20; width: 48; height: 4; color: "#ffb27a" }
                    Rectangle { x: parent.width - 20; y: parent.height - 64; width: 4; height: 48; color: "#ffb27a" }

                    // Focus crosshair.
                    Rectangle { anchors.centerIn: parent; width: 90; height: 2; color: "#a9ddf5"; opacity: 0.7 }
                    Rectangle { anchors.centerIn: parent; width: 2; height: 90; color: "#a9ddf5"; opacity: 0.7 }
                    Rectangle { anchors.centerIn: parent; width: 58; height: 58; radius: 29; color: "transparent"; border.color: "#f2762e"; border.width: 2; opacity: 0.8 }

                    Text {
                        anchors.top: parent.top; anchors.topMargin: 26; anchors.horizontalCenter: parent.horizontalCenter
                        text: root.mode === "full" ? "FULL SCREEN"
                            : root.mode === "window" ? "ACTIVE WINDOW"
                            : root.mode === "region" ? "REGION"
                            : root.delaySecs === 0 ? "NO DELAY" : (root.delaySecs + " SECOND DELAY")
                        color: "#fff7ed"; font.pixelSize: 14; font.bold: true; font.letterSpacing: 2
                    }

                    // Delay presets: pick how long the shutter waits.
                    RowLayout {
                        visible: root.mode === "delayed"
                        anchors.top: parent.top; anchors.topMargin: 56; anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 8
                        Repeater {
                            model: [0, 3, 5, 10]
                            Rectangle {
                                width: 64; height: 32; radius: 16
                                color: root.delaySecs === modelData ? "#f2762e" : "#14364e"
                                border.color: "#ffb27a"
                                Text { anchors.centerIn: parent; text: modelData + "s"; color: root.delaySecs === modelData ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                                MouseArea { anchors.fill: parent; onClicked: root.delaySecs = modelData }
                            }
                        }
                    }

                    // Mode dial.
                    RowLayout {
                        anchors.bottom: parent.bottom; anchors.bottomMargin: 18; anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 8
                        Repeater {
                            model: [
                                { id: "full", label: "FULL" },
                                { id: "window", label: "WINDOW" },
                                { id: "region", label: "REGION" },
                                { id: "delayed", label: "DELAY" }
                            ]
                            Rectangle {
                                width: 108; height: 34; radius: 17
                                color: root.mode === modelData.id ? "#a9ddf5" : "#14364e"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: modelData.label; color: root.mode === modelData.id ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 11 }
                                MouseArea { anchors.fill: parent; onClicked: root.mode = modelData.id }
                            }
                        }
                    }

                    // Shutter.
                    Rectangle {
                        width: 84; height: 84; radius: 42
                        anchors.bottom: parent.bottom; anchors.bottomMargin: 64
                        anchors.horizontalCenter: parent.horizontalCenter
                        color: "#f2762e"; border.color: "#fff7ed"; border.width: 4
                        Rectangle { anchors.centerIn: parent; width: 54; height: 54; radius: 27; color: "transparent"; border.color: "#0f2b3d"; border.width: 2 }
                        MouseArea { anchors.fill: parent; onClicked: root.send("capture", root.mode) }
                    }
                }

                // Filmstrip.
                Rectangle {
                    Layout.fillWidth: true; height: 126; radius: 8; color: "#14364e"; border.color: "#2a5a7a"
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 10; spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "RECENT SHOTS"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true; font.letterSpacing: 2 }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                visible: root.discardArmed
                                width: 70; height: 26; radius: 13
                                color: "#14364e"; border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "BACK"; color: "#fff7ed"; font.pixelSize: 11; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.backToCamera() }
                            }
                            Rectangle {
                                width: root.discardArmed ? 150 : 96; height: 26; radius: 13
                                color: "#ff8a7a"; border.color: "#fff7ed"
                                Text { anchors.centerIn: parent; text: root.discardArmed ? "CONFIRM DISCARD" : "DISCARD"; color: "#0f2b3d"; font.pixelSize: 11; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.discardSelected() }
                            }
                            Rectangle {
                                width: 96; height: 26; radius: 13
                                color: root.busy ? "#14364e" : "#a9ddf5"; border.color: "#fff7ed"
                                Text { anchors.centerIn: parent; text: "CLEAN"; color: root.busy ? "#b9d2e0" : "#0f2b3d"; font.pixelSize: 11; font.bold: true }
                                MouseArea { anchors.fill: parent; enabled: !root.busy; onClicked: root.cleanSelected() }
                            }
                            Rectangle {
                                width: 96; height: 26; radius: 13
                                color: "#a9ddf5"; border.color: "#fff7ed"
                                Text { anchors.centerIn: parent; text: "SHEET"; color: "#0f2b3d"; font.pixelSize: 11; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.openSheet() }
                            }
                            Rectangle {
                                width: 96; height: 26; radius: 13
                                color: "#f2762e"; border.color: "#fff7ed"
                                Text { anchors.centerIn: parent; text: "REDACT"; color: "#0f2b3d"; font.pixelSize: 11; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.openRedact() }
                            }
                        }
                        ListView {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            orientation: ListView.Horizontal
                            spacing: 10
                            clip: true
                            model: root.appData.shots || []
                            delegate: Rectangle {
                                width: 150; height: 62; radius: 4
                                color: root.selectedShot === index ? "#2a5a7a" : "#1d4a66"
                                border.color: root.selectedShot === index ? "#ffb27a" : "#a9ddf5"
                                border.width: root.selectedShot === index ? 2 : 1
                                Column {
                                    anchors.fill: parent; anchors.margins: 6
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideMiddle
                                        text: modelData.name
                                        color: "#fff7ed"; font.pixelSize: 11
                                    }
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideRight
                                        // Counted from chunk headers only;
                                        // contents are never read or shown.
                                        text: (modelData.metadataChunks === null || modelData.metadataChunks === undefined)
                                            ? "metadata unknown"
                                            : modelData.metadataChunks === 0
                                                ? "already clean"
                                                : modelData.metadataChunks + " metadata chunk"
                                                  + (modelData.metadataChunks === 1 ? "" : "s")
                                                  + " \u00b7 CLEAN strips"
                                        color: "#a9ddf5"; font.pixelSize: 10
                                    }
                                }
                                MouseArea { anchors.fill: parent; onClicked: { root.discardArmed = false; root.selectedShot = index } }
                            }
                        }
                    }
                }
            }

            // ---- Redact stage ------------------------------------------------
            ColumnLayout {
                visible: root.stage === 1
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 12

                RowLayout {
                    spacing: 10
                    Rectangle {
                        width: 70; height: 28; radius: 14
                        color: "#14364e"; border.color: "#a9ddf5"
                        Text { anchors.centerIn: parent; text: "CAMERA"; color: "#fff7ed"; font.pixelSize: 11; font.bold: true }
                        MouseArea { anchors.fill: parent; onClicked: root.backToCamera() }
                    }
                    Text { text: "REDACT STAGE"; color: "#ffb27a"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
                    Text { text: root.currentName(); color: "#b9d2e0"; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 12

                    // Fit-to-window preview with drag-select boxes.
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        color: "#081b27"
                        radius: 12
                        border.color: "#a9ddf5"
                        border.width: 2
                        clip: true

                        Item {
                            id: redactStage
                            anchors.fill: parent
                            anchors.margins: 14

                            Image {
                                id: preview
                                x: root.fitX; y: root.fitY
                                width: root.fitW; height: root.fitH
                                source: (root.stage === 1 && root.currentPath() !== "")
                                    ? encodeURI("file://" + root.currentPath()) : ""
                                fillMode: Image.Stretch
                                asynchronous: false
                                cache: false
                                onStatusChanged: {
                                    if (status === Image.Ready) {
                                        root.boxW = sourceSize.width
                                        root.boxH = sourceSize.height
                                    }
                                }
                            }

                            Repeater {
                                model: root.boxes
                                Rectangle {
                                    x: root.fitX + modelData[0] * root.fitScale
                                    y: root.fitY + modelData[1] * root.fitScale
                                    width: modelData[2] * root.fitScale
                                    height: modelData[3] * root.fitScale
                                    color: "#f2762e"; opacity: 0.25
                                    border.color: "#ffb27a"; border.width: 2
                                }
                            }

                            Rectangle {
                                visible: root.dragging
                                x: root.fitX + Math.min(root.dragX0, root.dragX1) * root.fitScale
                                y: root.fitY + Math.min(root.dragY0, root.dragY1) * root.fitScale
                                width: Math.abs(root.dragX1 - root.dragX0) * root.fitScale
                                height: Math.abs(root.dragY1 - root.dragY0) * root.fitScale
                                color: "#a9ddf5"; opacity: 0.3
                                border.color: "#a9ddf5"; border.width: 2
                            }

                            MouseArea {
                                anchors.fill: parent
                                enabled: root.stage === 1 && root.boxW > 0 && root.boxH > 0
                                onPressed: function(mouse) {
                                    root.dragX0 = root.clampInt((mouse.x - root.fitX) / root.fitScale, 0, root.boxW)
                                    root.dragY0 = root.clampInt((mouse.y - root.fitY) / root.fitScale, 0, root.boxH)
                                    root.dragX1 = root.dragX0
                                    root.dragY1 = root.dragY0
                                    root.dragging = true
                                }
                                onPositionChanged: function(mouse) {
                                    if (!root.dragging) return
                                    root.dragX1 = root.clampInt((mouse.x - root.fitX) / root.fitScale, 0, root.boxW)
                                    root.dragY1 = root.clampInt((mouse.y - root.fitY) / root.fitScale, 0, root.boxH)
                                }
                                onReleased: function(mouse) {
                                    if (!root.dragging) return
                                    root.dragX1 = root.clampInt((mouse.x - root.fitX) / root.fitScale, 0, root.boxW)
                                    root.dragY1 = root.clampInt((mouse.y - root.fitY) / root.fitScale, 0, root.boxH)
                                    root.dragging = false
                                    var bx = Math.min(root.dragX0, root.dragX1)
                                    var by = Math.min(root.dragY0, root.dragY1)
                                    var bw = Math.abs(root.dragX1 - root.dragX0)
                                    var bh = Math.abs(root.dragY1 - root.dragY0)
                                    if (bw > 0 && bh > 0) {
                                        var list = root.boxes.slice()
                                        list.push([bx, by, bw, bh])
                                        root.boxes = list
                                    }
                                }
                            }
                        }
                    }

                    // Box list and PIXELATE action.
                    Rectangle {
                        Layout.preferredWidth: 250
                        Layout.fillHeight: true
                        color: "#14364e"
                        radius: 8
                        border.color: "#2a5a7a"

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8

                            Text { text: "BOXES (" + root.boxes.length + ")"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true; font.letterSpacing: 2 }

                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 6
                                model: root.boxes
                                delegate: Rectangle {
                                    width: ListView.view ? ListView.view.width : 220
                                    height: 40
                                    radius: 4
                                    color: "#1d4a66"
                                    border.color: "#2a5a7a"
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        spacing: 6
                                        Text {
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                            text: (index + 1) + ": " + modelData[0] + "," + modelData[1] + " " + modelData[2] + "x" + modelData[3]
                                            color: "#fff7ed"; font.pixelSize: 11
                                        }
                                        Rectangle {
                                            width: 68; height: 24; radius: 4
                                            color: "#14364e"; border.color: "#a9ddf5"
                                            Text { anchors.centerIn: parent; text: "REMOVE"; color: "#fff7ed"; font.pixelSize: 9; font.bold: true }
                                            MouseArea { anchors.fill: parent; onClicked: root.removeBox(index) }
                                        }
                                    }
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                text: "Each drag adds one box in image pixels."
                                color: "#b9d2e0"; font.pixelSize: 10
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                height: 40; radius: 20
                                color: root.busy ? "#14364e" : "#f2762e"
                                border.color: "#fff7ed"
                                Text { anchors.centerIn: parent; text: "PIXELATE"; color: root.busy ? "#b9d2e0" : "#0f2b3d"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
                                MouseArea { anchors.fill: parent; enabled: !root.busy; onClicked: root.pixelate() }
                            }
                        }
                    }
                }
            }

            // ---- Sheet stage -------------------------------------------------
            ColumnLayout {
                visible: root.stage === 2
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 12

                onVisibleChanged: if (visible) {
                    sheetColsInput.text = root.sheetCols
                    sheetCellInput.text = root.sheetCell
                }

                RowLayout {
                    spacing: 10
                    Rectangle {
                        width: 70; height: 28; radius: 14
                        color: "#14364e"; border.color: "#a9ddf5"
                        Text { anchors.centerIn: parent; text: "BACK"; color: "#fff7ed"; font.pixelSize: 11; font.bold: true }
                        MouseArea { anchors.fill: parent; onClicked: root.backToCamera() }
                    }
                    Text { text: "SHEET STAGE"; color: "#ffb27a"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
                    Item { Layout.fillWidth: true }
                    Text { text: "COLUMNS"; color: "#b9d2e0"; font.pixelSize: 11; font.bold: true }
                    Rectangle {
                        width: 64; height: 28; radius: 6
                        color: "#081b27"; border.color: "#a9ddf5"
                        TextInput {
                            id: sheetColsInput
                            anchors.fill: parent; anchors.margins: 5
                            verticalAlignment: TextInput.AlignVCenter
                            horizontalAlignment: TextInput.AlignHCenter
                            color: "#fff7ed"; font.pixelSize: 12
                            selectByMouse: true
                            text: root.sheetCols
                            onTextEdited: root.sheetCols = text
                        }
                    }
                    Text { text: "CELL (PX)"; color: "#b9d2e0"; font.pixelSize: 11; font.bold: true }
                    Rectangle {
                        width: 76; height: 28; radius: 6
                        color: "#081b27"; border.color: "#a9ddf5"
                        TextInput {
                            id: sheetCellInput
                            anchors.fill: parent; anchors.margins: 5
                            verticalAlignment: TextInput.AlignVCenter
                            horizontalAlignment: TextInput.AlignHCenter
                            color: "#fff7ed"; font.pixelSize: 12
                            selectByMouse: true
                            text: root.sheetCell
                            onTextEdited: root.sheetCell = text
                        }
                    }
                    Rectangle {
                        width: 96; height: 28; radius: 14
                        color: root.busy ? "#14364e" : "#f2762e"
                        border.color: "#fff7ed"
                        Text { anchors.centerIn: parent; text: "BUILD SHEET"; color: root.busy ? "#b9d2e0" : "#0f2b3d"; font.pixelSize: 10; font.bold: true }
                        MouseArea { anchors.fill: parent; enabled: !root.busy; onClicked: root.buildSheet() }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: "#081b27"
                    radius: 12
                    border.color: "#a9ddf5"; border.width: 2
                    clip: true

                    Item {
                        id: sheetStage
                        anchors.fill: parent
                        anchors.margins: 14

                        Image {
                            id: sheetPreview
                            anchors.fill: parent
                            source: (root.stage === 2 && root.sheetPath !== "")
                                ? encodeURI("file://" + root.sheetPath) + "#" + root.sheetToken : ""
                            fillMode: Image.PreserveAspectFit
                            asynchronous: false
                            cache: false
                        }

                        Text {
                            anchors.centerIn: parent
                            visible: root.sheetPath === ""
                            text: "No sheet yet. Press BUILD SHEET to try again."
                            color: "#b9d2e0"; font.pixelSize: 12
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 118
                    color: "#14364e"
                    radius: 8
                    border.color: "#2a5a7a"

                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 8; spacing: 4
                        Text { text: "NUMBERED FILENAME MAP"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true; font.letterSpacing: 2 }
                        ListView {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 2
                            model: root.sheetMap
                            delegate: Text {
                                width: ListView.view ? ListView.view.width : 800
                                elide: Text.ElideMiddle
                                text: modelData
                                color: "#fff7ed"; font.pixelSize: 11
                            }
                        }
                    }
                }
            }
        }
    }
}
