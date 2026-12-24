// Flair Notes 0.2.0 -- paper notebook face: ruled cream page, spiral
// binding, index tabs. The Rust backend replaces @FLARIUM_DATA@.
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
    property string noteId: ""
    property string noteTitle: ""
    property string noteBody: ""
    property bool fileMode: false
    property string filePath: ""
    property string fileName: ""
    property bool trashMode: false
    property bool confirmEmpty: false
    property string tagFilter: ""
    property bool outlineOpen: false
    property var outlineHeadings: []
    property string outlineError: ""
    property int outlineSeq: 0
    property string goalTarget: ""
    property string goalText: ""
    property string goalError: ""
    property int goalSeq: 0
    property bool linksOpen: false

    function filteredNotes() {
        var all = root.appData.notes || []
        if (root.tagFilter === "") return all
        var out = []
        for (var i = 0; i < all.length; i++)
            if ((all[i].tags || []).indexOf(root.tagFilter) >= 0) out.push(all[i])
        return out
    }

    function clearNotePanels() {
        outlineSeq = outlineSeq + 1
        outlineOpen = false
        outlineHeadings = []
        outlineError = ""
        goalSeq = goalSeq + 1
        goalTarget = ""
        goalText = ""
        goalError = ""
        linksOpen = false
    }
    function currentNote() {
        var all = root.appData.notes || []
        for (var i = 0; i < all.length; i++)
            if (all[i].id === root.noteId) return all[i]
        return null
    }
    function openNoteById(id) {
        var all = root.appData.notes || []
        for (var i = 0; i < all.length; i++)
            if (all[i].id === id) { root.loadNote(all[i]); return }
    }
    function loadNote(n) {
        fileMode = false
        trashMode = false
        confirmEmpty = false
        filePath = ""
        fileName = ""
        noteId = n.id || ""
        noteTitle = n.title || ""
        noteBody = n.body || ""
        clearNotePanels()
    }
    function loadFile(f) {
        fileMode = true
        trashMode = false
        confirmEmpty = false
        filePath = f.path || ""
        fileName = f.name || "file"
        noteId = ""
        noteTitle = fileName
        noteBody = f.body || ""
        clearNotePanels()
    }
    function openOutline() {
        var seq = root.outlineSeq + 1
        root.outlineSeq = seq
        root.outlineOpen = true
        root.linksOpen = false
        root.outlineHeadings = []
        root.outlineError = ""
        var port = root.appData.bridgePort
        if (!port) {
            root.outlineError = "outline backend is not available"
            return
        }
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (seq !== root.outlineSeq) return
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    if (!r.ok) {
                        root.outlineError = r.message || "outline failed"
                        return
                    }
                    root.outlineHeadings = r.headings || []
                } catch (e) {
                    root.outlineError = "outline failed: bad reply from the backend"
                }
            } else {
                root.outlineError = "outline failed: could not reach the backend"
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "outline",
            body: root.noteBody
        }))
    }
    function requestGoal() {
        var seq = root.goalSeq + 1
        root.goalSeq = seq
        var port = root.appData.bridgePort
        if (!port) {
            root.goalError = "goal backend is not available"
            return
        }
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (seq !== root.goalSeq) return
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    if (!r.ok) {
                        root.goalError = r.message || "goal failed"
                        return
                    }
                    root.goalError = ""
                    root.goalText = r.message || ""
                } catch (e) {
                    root.goalError = "goal failed: bad reply from the backend"
                }
            } else {
                root.goalError = "goal failed: could not reach the backend"
            }
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: "goal",
            target: root.goalTarget,
            body: root.noteBody
        }))
    }
    // live-stats-start
    // Live editor counts, mirroring the Rust `stats` rules in
    // note_stats(): words are whitespace-separated, chars are Unicode
    // code points, a trailing newline adds no line, reading time is
    // 200 words a minute rounded up (empty is never "under a minute").
    function liveStatsText(body) {
        var t = body || ""
        var trimmed = t.trim()
        var words = trimmed === "" ? 0 : trimmed.split(/\s+/).length
        var chars = 0
        for (var i = 0; i < t.length; i++) {
            var c = t.charCodeAt(i)
            if (c >= 0xD800 && c <= 0xDBFF) i++ // surrogate pair = 1 char
            chars++
        }
        var lines = 0
        if (t !== "") {
            lines = t.split("\n").length
            if (t.charAt(t.length - 1) === "\n") lines--
        }
        var reading = ""
        if (words > 0) {
            var secs = Math.ceil(words * 60 / 200)
            reading = secs < 60 ? ", under a minute to read"
                : ", about " + Math.ceil(secs / 60) + " min to read"
        }
        return words + (words === 1 ? " word" : " words")
            + " \u00b7 " + chars + (chars === 1 ? " char" : " chars")
            + " \u00b7 " + lines + (lines === 1 ? " line" : " lines")
            + reading
    }
    // live-stats-end
    function send(action, extra) {
        var obj = { action: action }
        if (extra) for (var k in extra) obj[k] = extra[k]
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
    }
    Component.onCompleted: {
        if (appData.file && appData.file.path) loadFile(appData.file)
        else if (appData.notes && appData.notes.length > 0) loadNote(appData.notes[0])
    }

    fullRepresentation: Rectangle {
        implicitWidth: 900
        implicitHeight: 600
        color: "#0f2b3d"

        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        RowLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 14

            // Index tabs / notes list on the left.
            Rectangle {
                Layout.preferredWidth: 250
                Layout.fillHeight: true
                color: "#14364e"
                radius: 8
                border.color: "#2a5a7a"
                border.width: 1

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    Text {
                        text: root.fileMode ? "OPEN FILE" : "INDEX"
                        color: "#ffb27a"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2
                    }
                    Rectangle {
                        visible: root.fileMode
                        Layout.fillWidth: true
                        height: 92
                        radius: 4
                        color: "#0f2b3d"
                        border.color: "#ffb27a"
                        border.width: 1
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 3
                            Text {
                                Layout.fillWidth: true
                                text: root.fileName
                                color: "#fff7ed"; font.pixelSize: 13; font.bold: true
                                elide: Text.ElideMiddle
                            }
                            Text {
                                Layout.fillWidth: true
                                text: root.filePath
                                color: "#b9d2e0"; font.pixelSize: 10
                                elide: Text.ElideMiddle
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "SAVE FILE writes to this path"
                                color: "#a9ddf5"; font.pixelSize: 10
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                    ListView {
                        visible: !root.fileMode
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: root.trashMode ? (root.appData.trash || []) : root.filteredNotes()
                        delegate: Rectangle {
                            width: ListView.view.width
                            height: 46
                            radius: 4
                            color: !root.fileMode && root.noteId === modelData.id ? "#a9ddf5" : "#1d4a66"
                            border.color: !root.fileMode && root.noteId === modelData.id ? "#fff7ed" : "#2a5a7a"
                            Column {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 8
                                anchors.topMargin: 6
                                spacing: 1
                                Text {
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: modelData.title
                                    color: !root.fileMode && root.noteId === modelData.id ? "#0f2b3d" : "#fff7ed"
                                    font.pixelSize: 14
                                }
                                Text {
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: root.trashMode ? modelData.id
                                        : (modelData.pinned ? "pinned \u00b7 " : "")
                                        + ((modelData.words || 0) === 0 ? "empty"
                                        : (modelData.reading_seconds || 0) < 60
                                            ? modelData.words + " words, under a minute"
                                            : modelData.words + " words, about "
                                                + Math.ceil(modelData.reading_seconds / 60) + " min")
                                        + ((modelData.checklist_total || 0) > 0
                                            ? " \u00b7 checklist " + modelData.checklist_done
                                                + "/" + modelData.checklist_total + " done"
                                            : "")
                                        + ((modelData.tags || []).length > 0
                                            ? " \u00b7 #" + modelData.tags.join(" #") : "")
                                    color: !root.fileMode && root.noteId === modelData.id ? "#0f2b3d" : "#a9ddf5"
                                    font.pixelSize: 10
                                }
                            }
                            MouseArea { anchors.fill: parent; onClicked: if (!root.trashMode) root.loadNote(modelData) }
                        }
                    }
                    ColumnLayout {
                        visible: !root.fileMode && !root.trashMode
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            text: (root.appData.tags || []).length === 0
                                ? "TAGS \u00b7 none yet (write #word in a note)"
                                : root.tagFilter === "" ? "TAGS \u00b7 tap to filter"
                                : "TAGS \u00b7 showing #" + root.tagFilter + " only, tap it to clear"
                            color: "#ffb27a"; font.pixelSize: 10; font.bold: true
                            wrapMode: Text.Wrap; Layout.fillWidth: true
                        }
                        Repeater {
                            model: (root.appData.tags || []).slice(0, 8)
                            delegate: Rectangle {
                                Layout.fillWidth: true
                                height: 22
                                radius: 4
                                color: root.tagFilter === modelData.tag ? "#f2762e" : "#1d4a66"
                                border.color: "#2a5a7a"
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.left: parent.left; anchors.leftMargin: 10
                                    text: "#" + modelData.tag + "  \u00b7  " + modelData.count
                                        + (modelData.count === 1 ? " note" : " notes")
                                    color: root.tagFilter === modelData.tag ? "#0f2b3d" : "#fff7ed"
                                    font.pixelSize: 11
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    onClicked: root.tagFilter =
                                        root.tagFilter === modelData.tag ? "" : modelData.tag
                                }
                            }
                        }
                        Text {
                            visible: (root.appData.tags || []).length > 8
                            text: "+ " + ((root.appData.tags || []).length - 8)
                                + " more tag(s) \u00b7 flarium-notes tags lists them all"
                            color: "#a9ddf5"; font.pixelSize: 10
                            wrapMode: Text.Wrap; Layout.fillWidth: true
                        }
                    }
                    Rectangle {
                        visible: !root.fileMode
                        Layout.fillWidth: true
                        height: 30
                        radius: 4
                        color: root.trashMode ? "#a9ddf5" : "#1d4a66"
                        border.color: "#2a5a7a"
                        Text { anchors.centerIn: parent; text: root.trashMode ? "BACK TO NOTES" : "TRASH VIEW"; color: root.trashMode ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 11 }
                        MouseArea { anchors.fill: parent; onClicked: { root.trashMode = !root.trashMode; root.confirmEmpty = false } }
                    }
                    Rectangle {
                        visible: !root.fileMode && !root.trashMode
                        Layout.fillWidth: true
                        height: 40
                        radius: 4
                        color: "#f2762e"
                        Text { anchors.centerIn: parent; text: "NEW NOTE"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: root.send("new", { title: "Untitled", body: "" })
                        }
                    }
                }
            }

            // The ruled notebook page.
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#fff7ed"
                radius: 6
                border.color: "#ffb27a"
                border.width: 2

                // Ruled lines.
                Repeater {
                    model: 18
                    Rectangle {
                        x: 52; y: 96 + index * 26
                        width: parent.width - 78; height: 1
                        color: "#a9ddf5"; opacity: 0.35
                    }
                }
                // Spiral binding down the left edge.
                Repeater {
                    model: 12
                    Rectangle {
                        x: 16; y: 34 + index * 44
                        width: 24; height: 8; radius: 4
                        color: "#a9ddf5"
                        Rectangle { x: 4; y: 2; width: 6; height: 4; radius: 2; color: "#0f2b3d" }
                    }
                }

                ColumnLayout {
                    visible: root.trashMode
                    anchors.fill: parent
                    anchors.leftMargin: 64
                    anchors.rightMargin: 24
                    anchors.topMargin: 20
                    anchors.bottomMargin: 18
                    spacing: 10

                    Text {
                        Layout.fillWidth: true
                        text: "TRASH"
                        color: "#0f2b3d"
                        font.pixelSize: 24
                        font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        text: (root.appData.trash || []).length + " trashed note(s); emptying removes them for good"
                        color: "#14364e"
                        font.pixelSize: 12
                    }
                    Rectangle { Layout.fillWidth: true; height: 2; color: "#f2762e"; opacity: 0.6 }
                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 4
                        model: root.appData.trash || []
                        delegate: Text {
                            width: ListView.view.width
                            elide: Text.ElideRight
                            text: modelData.id + "  \u00b7  " + modelData.title
                            color: "#14364e"
                            font.pixelSize: 14
                        }
                    }
                    Text {
                        visible: !root.confirmEmpty
                        text: "EMPTY TRASH clears every trashed note"
                        color: "#14364e"
                        font.pixelSize: 11
                    }
                    Rectangle {
                        visible: !root.confirmEmpty
                        width: 150; height: 38; radius: 4; color: "#f2762e"
                        Text { anchors.centerIn: parent; text: "EMPTY TRASH"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                        MouseArea { anchors.fill: parent; onClicked: root.confirmEmpty = true }
                    }
                    Text {
                        visible: root.confirmEmpty
                        Layout.fillWidth: true
                        text: "Remove every trashed note? This cannot be undone."
                        color: "#5a1f1f"
                        font.pixelSize: 13
                        font.bold: true
                        wrapMode: Text.Wrap
                    }
                    Row { spacing: 10; visible: root.confirmEmpty
                        Rectangle {
                            width: 130; height: 38; radius: 4; color: "#5a1f1f"
                            Text { anchors.centerIn: parent; text: "YES, EMPTY"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.send("empty-trash", {}) }
                        }
                        Rectangle {
                            width: 110; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "KEEP THEM"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: { root.confirmEmpty = false } }
                        }
                    }
                }

                ColumnLayout {
                    visible: !root.trashMode
                    anchors.fill: parent
                    anchors.leftMargin: 64
                    anchors.rightMargin: 24
                    anchors.topMargin: 20
                    anchors.bottomMargin: 18
                    spacing: 8

                    Text {
                        visible: root.fileMode
                        Layout.fillWidth: true
                        text: root.fileName
                        color: "#0f2b3d"
                        font.pixelSize: 24
                        font.bold: true
                        elide: Text.ElideMiddle
                    }
                    TextInput {
                        visible: !root.fileMode
                        Layout.fillWidth: true
                        text: root.noteTitle
                        color: "#0f2b3d"
                        font.pixelSize: 24
                        font.bold: true
                        selectByMouse: true
                        onTextChanged: if (activeFocus) root.noteTitle = text
                    }
                    Text {
                        visible: root.fileMode
                        Layout.fillWidth: true
                        text: "Editing " + root.filePath + " -- SAVE FILE writes back to this file"
                        color: "#14364e"; font.pixelSize: 11
                        elide: Text.ElideMiddle
                    }
                    Rectangle { Layout.fillWidth: true; height: 2; color: "#f2762e"; opacity: 0.6 }
                    TextEdit {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        text: root.noteBody
                        color: "#14364e"
                        font.pixelSize: 15
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                        onTextChanged: if (activeFocus) root.noteBody = text
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.liveStatsText(root.noteBody)
                            + (!root.fileMode && root.currentNote()
                                && root.currentNote().body !== root.noteBody
                                ? " \u00b7 unsaved edits" : "")
                        color: "#4f6f82"; font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    RowLayout {
                        spacing: 8
                        Text { text: "WORD GOAL"; color: "#f2762e"; font.pixelSize: 11; font.bold: true }
                        Rectangle {
                            width: 110; height: 30; radius: 4
                            color: "#fff7ed"; border.color: "#a9ddf5"; border.width: 1
                            TextInput {
                                id: goalTargetInput
                                anchors.fill: parent
                                anchors.leftMargin: 6; anchors.rightMargin: 6
                                verticalAlignment: TextInput.AlignVCenter
                                text: root.goalTarget
                                color: "#0f2b3d"; font.pixelSize: 12
                                selectByMouse: true
                                onTextChanged: if (activeFocus) root.goalTarget = text
                            }
                        }
                        Rectangle {
                            width: 70; height: 30; radius: 4; color: "#f2762e"
                            Text { anchors.centerIn: parent; text: "GOAL"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 11 }
                            MouseArea { anchors.fill: parent; onClicked: root.requestGoal() }
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: root.goalText !== ""
                            text: root.goalText
                            color: "#14364e"; font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                    }
                    Text {
                        visible: root.goalError !== ""
                        Layout.fillWidth: true
                        text: root.goalError
                        color: "#5a1f1f"; font.pixelSize: 12; font.bold: true
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Word goal is not stored \u2014 enter a target each time."
                        color: "#4f6f82"; font.pixelSize: 10
                    }
                    RowLayout {
                        spacing: 10
                        Rectangle {
                            visible: root.fileMode
                            width: 132; height: 38; radius: 4; color: "#f2762e"
                            Text { anchors.centerIn: parent; text: "SAVE FILE"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: if (root.filePath !== "") root.send("save-file", { path: root.filePath, body: root.noteBody })
                            }
                        }
                        Rectangle {
                            visible: root.fileMode
                            width: 142; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "SAVE TO NOTES"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: if (root.filePath !== "") root.send("new", { title: root.fileName, body: root.noteBody })
                            }
                        }
                        Rectangle {
                            visible: !root.fileMode
                            width: 110; height: 38; radius: 4; color: "#f2762e"
                            Text { anchors.centerIn: parent; text: "SAVE"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.send("save", { id: root.noteId, title: root.noteTitle, body: root.noteBody }) }
                        }
                        Rectangle {
                            visible: !root.fileMode
                            width: 110; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "TRASH"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: if (root.noteId !== "") root.send("delete", { id: root.noteId }) }
                        }
                        Rectangle {
                            width: 110; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "OUTLINE"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.openOutline() }
                        }
                        Rectangle {
                            visible: !root.fileMode
                            width: 110; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "LINKS"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: { root.linksOpen = !root.linksOpen; if (root.linksOpen) root.outlineOpen = false } }
                        }
                        Item { Layout.fillWidth: true }
                        Text { text: "Flair Notes"; color: "#b9d2e0"; font.pixelSize: 12 }
                    }
                }

                // Outline panel: scrollable headings for the editor text,
                // indented by level with 1-based line numbers. Closed when
                // the selection moves so it never shows another note.
                Rectangle {
                    visible: root.outlineOpen && !root.trashMode
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.rightMargin: 18
                    anchors.topMargin: 20
                    anchors.bottomMargin: 18
                    width: 250
                    radius: 6
                    color: "#14364e"
                    border.color: "#ffb27a"
                    border.width: 1
                    z: 2
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 8
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "OUTLINE"; color: "#ffb27a"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 2 }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                width: 54; height: 24; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "CLOSE"; color: "#fff7ed"; font.pixelSize: 10; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.outlineOpen = false }
                            }
                        }
                        ListView {
                            visible: root.outlineHeadings.length > 0
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 4
                            model: root.outlineHeadings
                            delegate: Text {
                                width: ListView.view.width
                                text: modelData.text + "  (line " + modelData.line + ")"
                                leftPadding: Math.max(0, (modelData.level - 1) * 12)
                                color: "#fff7ed"
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                        Text {
                            visible: root.outlineHeadings.length === 0
                            Layout.fillWidth: true
                            text: root.outlineError !== ""
                                ? root.outlineError
                                : "No headings yet (add a line starting with # )"
                            color: root.outlineError !== "" ? "#ffb27a" : "#a9ddf5"
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                    }
                }

                // Links panel: outgoing [[Title]] + backlinks for the open
                // note, from saved bodies (same rows as `links --json`).
                // Broken/ambiguous are named, never guessed; tapping an
                // ok target or a backlink opens that note.
                Rectangle {
                    visible: root.linksOpen && !root.trashMode && !root.fileMode
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.rightMargin: 18
                    anchors.topMargin: 20
                    anchors.bottomMargin: 18
                    width: 250
                    radius: 6
                    color: "#14364e"
                    border.color: "#ffb27a"
                    border.width: 1
                    z: 2
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 8
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "LINKS"; color: "#ffb27a"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 2 }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                width: 54; height: 24; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "CLOSE"; color: "#fff7ed"; font.pixelSize: 10; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.linksOpen = false }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "From saved notes \u2014 SAVE, then reopen to refresh."
                            color: "#a9ddf5"; font.pixelSize: 10; wrapMode: Text.Wrap
                        }
                        Text { text: "LINKS TO"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true }
                        Text {
                            visible: !root.currentNote() || (root.currentNote().links || []).length === 0
                            Layout.fillWidth: true
                            text: "Nowhere yet (write [[Title]] to link a note)"
                            color: "#a9ddf5"; font.pixelSize: 12; wrapMode: Text.Wrap
                        }
                        Repeater {
                            model: root.currentNote() ? (root.currentNote().links || []) : []
                            delegate: ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    Layout.fillWidth: true
                                    text: "[[" + modelData.target + "]]"
                                        + (modelData.status === "broken" ? " \u00b7 broken (no live note with that title)"
                                        : modelData.status === "ambiguous" ? " \u00b7 ambiguous (" + modelData.notes.length + " notes share that title), tap one:"
                                        : " \u00b7 tap to open")
                                    color: modelData.status === "ok" ? "#fff7ed" : "#ffb27a"
                                    font.pixelSize: 12; wrapMode: Text.Wrap
                                    MouseArea {
                                        anchors.fill: parent
                                        enabled: modelData.status === "ok"
                                        onClicked: root.openNoteById(modelData.notes[0].id)
                                    }
                                }
                                Repeater {
                                    model: modelData.status === "ambiguous" ? modelData.notes : []
                                    delegate: Text {
                                        Layout.fillWidth: true
                                        leftPadding: 14
                                        text: "\u2192 " + modelData.title
                                        color: "#a9ddf5"; font.pixelSize: 12; wrapMode: Text.Wrap
                                        MouseArea { anchors.fill: parent; onClicked: root.openNoteById(modelData.id) }
                                    }
                                }
                            }
                        }
                        Text { text: "LINKED FROM"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true }
                        Text {
                            visible: !root.currentNote() || (root.currentNote().backlinks || []).length === 0
                            Layout.fillWidth: true
                            text: "Nobody yet"
                            color: "#a9ddf5"; font.pixelSize: 12; wrapMode: Text.Wrap
                        }
                        Repeater {
                            model: root.currentNote() ? (root.currentNote().backlinks || []) : []
                            delegate: Text {
                                Layout.fillWidth: true
                                text: "\u2192 " + modelData.title
                                color: "#fff7ed"; font.pixelSize: 12; wrapMode: Text.Wrap
                                MouseArea { anchors.fill: parent; onClicked: root.openNoteById(modelData.id) }
                            }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }
            }
        }
    }
}
