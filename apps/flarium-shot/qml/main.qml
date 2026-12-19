// Flair Shot 0.2.0 -- camera viewfinder face: mode dial, shutter, filmstrip.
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

    function send(action, value) {
        var obj = { action: action }
        if (value) obj.mode = value
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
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
                Text { text: "MODE: " + root.mode.toUpperCase(); color: "#a9ddf5"; font.pixelSize: 12; font.bold: true }
            }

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
                        : "3 SECOND DELAY"
                    color: "#fff7ed"; font.pixelSize: 14; font.bold: true; font.letterSpacing: 2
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
                            { id: "delayed", label: "3s DELAY" }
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
                Layout.fillWidth: true; height: 112; radius: 8; color: "#14364e"; border.color: "#2a5a7a"
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 10; spacing: 6
                    Text { text: "RECENT SHOTS"; color: "#ffb27a"; font.pixelSize: 11; font.bold: true; font.letterSpacing: 2 }
                    ListView {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        orientation: ListView.Horizontal
                        spacing: 10
                        clip: true
                        model: root.appData.shots || []
                        delegate: Rectangle {
                            width: 150; height: 62; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text {
                                anchors.fill: parent; anchors.margins: 6
                                verticalAlignment: Text.AlignVCenter; horizontalAlignment: Text.AlignHCenter
                                elide: Text.ElideMiddle
                                text: modelData.name
                                color: "#fff7ed"; font.pixelSize: 11
                            }
                        }
                    }
                }
            }
        }
    }
}
