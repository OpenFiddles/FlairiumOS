// Flair Store 0.2.0 -- shopfront face: awning, hero shelf, cards.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root
    preferredRepresentation: fullRepresentation
    implicitWidth: 940
    implicitHeight: 640

    property var appData: @FLARIUM_DATA@
    property string query: ""
    property string selected: ""
    property string selectedVersion: ""
    property bool selectedInstalled: false

    function send(action, pkg) {
        var obj = { action: action }
        if (pkg) obj.package = pkg
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
    }
    function visiblePackages() {
        var list = root.appData.packages || []
        if (root.query === "") return list
        var q = root.query.toLowerCase()
        var out = []
        for (var i = 0; i < list.length; i++) {
            var p = list[i]
            if (p.name.toLowerCase().indexOf(q) >= 0 ||
                (p.description || "").toLowerCase().indexOf(q) >= 0) out.push(p)
        }
        return out
    }

    fullRepresentation: Rectangle {
        implicitWidth: 940
        implicitHeight: 640
        color: "#0f2b3d"

        // Awning stripes.
        Row {
            id: awning
            width: parent.width; height: 54
            Repeater {
                model: 16
                Rectangle { width: awning.width / 16; height: awning.height; color: index % 2 === 0 ? "#f2762e" : "#fff7ed" }
            }
        }
        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        ColumnLayout {
            anchors.fill: parent
            anchors.topMargin: 66
            anchors.leftMargin: 22
            anchors.rightMargin: 22
            anchors.bottomMargin: 18
            spacing: 12

            RowLayout {
                spacing: 12
                Text { text: "FLair Store".replace("FLair", "Flair"); color: "#ffb27a"; font.pixelSize: 28; font.bold: true }
                Item { Layout.fillWidth: true }
                Rectangle {
                    width: 280; height: 36; radius: 18; color: "#14364e"; border.color: "#a9ddf5"; border.width: 1
                    TextInput {
                        anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 12
                        verticalAlignment: Text.AlignVCenter
                        color: "#fff7ed"; font.pixelSize: 14
                        text: root.query
                        onTextChanged: if (activeFocus) root.query = text
                    }
                    Text { anchors.left: parent.left; anchors.leftMargin: 16; anchors.verticalCenter: parent.verticalCenter; text: "Search packages"; color: "#b9d2e0"; visible: root.query === "" }
                }
                Rectangle {
                    width: 130; height: 36; radius: 4; color: root.appData.indexAvailable ? "#1d4a66" : "#f2762e"; border.color: "#a9ddf5"
                    Text { anchors.centerIn: parent; text: "FETCH INDEX"; color: root.appData.indexAvailable ? "#fff7ed" : "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; onClicked: root.send("update", "") }
                }
            }

            Rectangle {
                Layout.fillWidth: true; height: 64; radius: 8; color: "#14364e"; border.color: "#2a5a7a"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 14; spacing: 16
                    Rectangle { width: 38; height: 38; radius: 19; color: "#f2762e"; Text { anchors.centerIn: parent; text: "F"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 18 } }
                    ColumnLayout {
                        spacing: 2
                        Text { text: "Hero shelf"; color: "#fff7ed"; font.pixelSize: 16; font.bold: true }
                        Text { text: root.appData.indexAvailable ? "Packages from AirCake's signed indexes. Install and remove straight through AirCake." : "No cached index yet. Press Fetch Index to run aircake update."; color: "#b9d2e0"; font.pixelSize: 12 }
                    }
                }
            }

            ListView {
                id: grid
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 10
                model: root.visiblePackages()
                delegate: Rectangle {
                    width: grid.width
                    height: 72
                    radius: 8
                    color: root.selected === modelData.name ? "#1d4a66" : "#14364e"
                    border.color: modelData.installed ? "#a9ddf5" : "#2a5a7a"
                    border.width: 1
                    RowLayout {
                        anchors.fill: parent; anchors.margins: 12; spacing: 14
                        Rectangle {
                            width: 44; height: 44; radius: 8; color: "#1d4a66"; border.color: "#ffb27a"
                            Text { anchors.centerIn: parent; text: (modelData.name || "?").charAt(0).toUpperCase(); color: "#ffb27a"; font.pixelSize: 20; font.bold: true }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 2
                            Text { text: modelData.name + "  " + (modelData.version || ""); color: "#fff7ed"; font.pixelSize: 15; font.bold: true }
                            Text { text: modelData.description || ""; color: "#b9d2e0"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                        }
                        Rectangle {
                            width: 94; height: 32; radius: 4
                            color: modelData.installed ? "#1d4a66" : "#f2762e"
                            border.color: modelData.installed ? "#a9ddf5" : "#f2762e"
                            Text { anchors.centerIn: parent; text: modelData.installed ? "INSTALLED" : "INSTALL"; color: modelData.installed ? "#fff7ed" : "#0f2b3d"; font.bold: true; font.pixelSize: 11 }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: {
                                    root.selected = modelData.name
                                    root.send(modelData.installed ? "remove" : "install", modelData.name)
                                }
                            }
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: (root.appData.packages || []).length + " packages known"
            }
        }
    }
}
