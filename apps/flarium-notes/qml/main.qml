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

    property var appData: @FLARIUM_DATA@
    property string noteId: ""
    property string noteTitle: ""
    property string noteBody: ""

    function loadNote(n) {
        noteId = n.id || ""
        noteTitle = n.title || ""
        noteBody = n.body || ""
    }
    function send(action, extra) {
        var obj = { action: action }
        if (extra) for (var k in extra) obj[k] = extra[k]
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
    }
    Component.onCompleted: {
        if (appData.notes && appData.notes.length > 0) loadNote(appData.notes[0])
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
                    Text { text: "INDEX"; color: "#ffb27a"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: root.appData.notes || []
                        delegate: Rectangle {
                            width: ListView.view.width
                            height: 46
                            radius: 4
                            color: root.noteId === modelData.id ? "#a9ddf5" : "#1d4a66"
                            border.color: root.noteId === modelData.id ? "#fff7ed" : "#2a5a7a"
                            Text {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 8
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                                text: modelData.title
                                color: root.noteId === modelData.id ? "#0f2b3d" : "#fff7ed"
                                font.pixelSize: 14
                            }
                            MouseArea { anchors.fill: parent; onClicked: root.loadNote(modelData) }
                        }
                    }
                    Rectangle {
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
                    anchors.fill: parent
                    anchors.leftMargin: 64
                    anchors.rightMargin: 24
                    anchors.topMargin: 20
                    anchors.bottomMargin: 18
                    spacing: 8

                    TextInput {
                        Layout.fillWidth: true
                        text: root.noteTitle
                        color: "#0f2b3d"
                        font.pixelSize: 24
                        font.bold: true
                        selectByMouse: true
                        onTextChanged: if (activeFocus) root.noteTitle = text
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
                            width: 110; height: 38; radius: 4; color: "#f2762e"
                            Text { anchors.centerIn: parent; text: "SAVE"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.send("save", { id: root.noteId, title: root.noteTitle, body: root.noteBody }) }
                        }
                        Rectangle {
                            width: 110; height: 38; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "DELETE"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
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
