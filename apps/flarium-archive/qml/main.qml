// Flair Archive 0.2.0 -- file cabinet face: drawers, manila folder,
// extract stamp.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root
    preferredRepresentation: fullRepresentation
    implicitWidth: 900
    implicitHeight: 620
    // plasmawindowed takes the window minimum size from the Layout
    // attached properties; without these the window opens at the tiny
    // 160x160 fallback and clips the app UI.
    Layout.minimumWidth: 900
    Layout.minimumHeight: 620

    property var appData: @FLARIUM_DATA@
    property string selected: ""
    property string selectedName: ""
    property string selectedEntry: ""
    property string openedPath: ""
    property string openedName: ""
    property var openedEntries: []
    property string openedLargest: ""
    property string openedDuplicates: ""

    Component.onCompleted: {
        if (appData.opened && appData.opened.path) {
            openedPath = appData.opened.path
            openedName = appData.opened.name || "archive"
            openedEntries = appData.opened.entries || []
            openedLargest = appData.opened.largest || ""
            openedDuplicates = appData.opened.duplicates || ""
            selected = openedPath
            selectedName = openedName
        }
    }

    function send(action, path, dest, entry) {
        var obj = { action: action }
        if (path) obj.path = path
        if (dest) obj.dest = dest
        if (entry) obj.entry = entry
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
    }

    fullRepresentation: Rectangle {
        implicitWidth: 900
        implicitHeight: 620
        color: "#0f2b3d"

        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 14

            RowLayout {
                spacing: 12
                Text { text: "Flair Archive"; color: "#ffb27a"; font.pixelSize: 26; font.bold: true }
                Text { text: "file cabinet -- Downloads, Documents, Home"; color: "#b9d2e0"; font.pixelSize: 12 }
                Item { Layout.fillWidth: true }
                Rectangle {
                    width: 110; height: 34; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                    Text { anchors.centerIn: parent; text: "REFRESH"; color: "#fff7ed"; font.bold: true; font.pixelSize: 11 }
                    MouseArea { anchors.fill: parent; onClicked: root.send("refresh", "") }
                }
            }

            // Top drawer: the archive list.
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                border.width: 2

                // Drawer handle.
                Rectangle {
                    anchors.top: parent.top; anchors.topMargin: 10
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 150; height: 12; radius: 6
                    color: "#ffb27a"
                    Rectangle { anchors.centerIn: parent; width: 100; height: 4; radius: 2; color: "#0f2b3d" }
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    anchors.topMargin: 34
                    spacing: 8
                    Rectangle {
                        visible: root.openedPath !== ""
                        Layout.fillWidth: true
                        Layout.preferredHeight: 250
                        radius: 6
                        color: "#0f2b3d"
                        border.color: "#ffb27a"
                        border.width: 1
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4
                            Text {
                                Layout.fillWidth: true
                                text: "OPENED: " + root.openedName + " (" + root.openedEntries.length + " entries)"
                                color: "#fff7ed"; font.pixelSize: 13; font.bold: true
                                elide: Text.ElideMiddle
                            }
                            Text {
                                Layout.fillWidth: true
                                text: root.openedPath
                                color: "#b9d2e0"; font.pixelSize: 10
                                elide: Text.ElideMiddle
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: root.openedLargest !== ""
                                text: root.openedLargest
                                color: "#ffb27a"; font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: root.openedDuplicates !== ""
                                text: root.openedDuplicates
                                color: "#b9d2e0"; font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }
                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 2
                                model: root.openedEntries
                                delegate: Rectangle {
                                    width: ListView.view.width
                                    height: 20
                                    radius: 2
                                    color: root.selectedEntry === modelData ? "#a9ddf5" : "transparent"
                                    Text {
                                        anchors.fill: parent
                                        verticalAlignment: Text.AlignVCenter
                                        text: modelData
                                        color: root.selectedEntry === modelData ? "#0f2b3d" : "#a9ddf5"
                                        font.pixelSize: 12
                                        elide: Text.ElideMiddle
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        onClicked: root.selectedEntry = (root.selectedEntry === modelData ? "" : modelData)
                                    }
                                }
                            }
                        }
                    }
                    Text { text: "ARCHIVES"; color: "#ffb27a"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 2 }
                    ListView {
                        id: list
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: root.appData.archives || []
                        delegate: Rectangle {
                            width: list.width
                            height: 46
                            radius: 4
                            color: root.selected === modelData.path ? "#a9ddf5" : "#1d4a66"
                            border.color: root.selected === modelData.path ? "#fff7ed" : "#2a5a7a"
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 10; spacing: 10
                                // Manila folder tab.
                                Rectangle { width: 26; height: 18; radius: 2; color: "#ffb27a" }
                                Text {
                                    Layout.fillWidth: true
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideMiddle
                                    text: modelData.name
                                    color: root.selected === modelData.path ? "#0f2b3d" : "#fff7ed"
                                    font.pixelSize: 14
                                }
                                Text {
                                    text: Math.max(1, Math.round(modelData.size / 1024)) + " KB"
                                    color: root.selected === modelData.path ? "#14364e" : "#b9d2e0"
                                    font.pixelSize: 11
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: {
                                    root.selected = modelData.path
                                    root.selectedName = modelData.name
                                }
                            }
                        }
                    }
                }
            }

            // Bottom drawer: extract stamp.
            Rectangle {
                Layout.fillWidth: true
                height: 92
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                border.width: 2

                RowLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 14
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 3
                        Text {
                            text: root.selected === "" ? "Select an archive" : root.selectedName
                            color: "#fff7ed"; font.pixelSize: 15; font.bold: true
                            elide: Text.ElideMiddle; Layout.fillWidth: true
                        }
                        Text {
                            text: root.selected === "" ? "Pick a file from the drawer to list or extract it." : root.selected
                            color: "#b9d2e0"; font.pixelSize: 11
                            elide: Text.ElideMiddle; Layout.fillWidth: true
                        }
                    }
                    Rectangle {
                        width: 112; height: 44; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                        opacity: root.selected === "" ? 0.45 : 1
                        Text { anchors.centerIn: parent; text: "LIST"; color: "#fff7ed"; font.bold: true }
                        MouseArea { anchors.fill: parent; onClicked: if (root.selected !== "") root.send("list", root.selected) }
                    }
                    Rectangle {
                        width: 112; height: 44; radius: 4; color: "#1d4a66"; border.color: "#ffb27a"
                        opacity: root.selected === "" ? 0.45 : 1
                        Text { anchors.centerIn: parent; text: "LARGEST"; color: "#fff7ed"; font.bold: true }
                        MouseArea { anchors.fill: parent; onClicked: if (root.selected !== "") root.send("largest", root.selected) }
                    }
                    Rectangle {
                        width: 132; height: 44; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                        opacity: root.selected === "" ? 0.45 : 1
                        Text { anchors.centerIn: parent; text: "DUPLICATES"; color: "#fff7ed"; font.bold: true }
                        MouseArea { anchors.fill: parent; onClicked: if (root.selected !== "") root.send("duplicates", root.selected) }
                    }
                    Rectangle {
                        width: 132; height: 44; radius: 4; color: "#f2762e"
                        opacity: root.selected === "" ? 0.45 : 1
                        Text { anchors.centerIn: parent; text: "EXTRACT"; color: "#0f2b3d"; font.bold: true }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: if (root.selected !== "") {
                                var cut = root.selected.lastIndexOf("/")
                                var dir = cut >= 0 ? root.selected.substring(0, cut) : "."
                                var dest = dir + "/" + root.selectedName + "-extracted"
                                if (root.selectedEntry !== "") {
                                    root.send("extract", root.selected, dest, root.selectedEntry)
                                } else {
                                    root.send("extract", root.selected, dest)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
