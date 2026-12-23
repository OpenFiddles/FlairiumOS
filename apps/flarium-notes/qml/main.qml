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

    function filteredNotes() {
        var all = root.appData.notes || []
        if (root.tagFilter === "") return all
        var out = []
        for (var i = 0; i < all.length; i++)
            if ((all[i].tags || []).indexOf(root.tagFilter) >= 0) out.push(all[i])
        return out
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
    }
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
                        Item { Layout.fillWidth: true }
                        Text { text: "Flair Notes"; color: "#b9d2e0"; font.pixelSize: 12 }
                    }
                }
            }
        }
    }
}
