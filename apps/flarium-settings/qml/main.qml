// Flair Settings 0.2.0 -- sidebar categories face.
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
    property string page: "appearance"

    function send(action, value) {
        var obj = { action: action }
        if (value) obj.value = value
        console.log("FLARIUM_ACTION " + JSON.stringify(obj))
        Qt.quit()
    }

    fullRepresentation: Rectangle {
        implicitWidth: 900
        implicitHeight: 600
        color: "#0f2b3d"

        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        RowLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 14

            // Sidebar categories.
            Rectangle {
                Layout.preferredWidth: 230
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 6
                    Text { text: "SETTINGS"; color: "#ffb27a"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
                    Repeater {
                        model: [
                            { id: "appearance", label: "Appearance" },
                            { id: "night", label: "Night Light" },
                            { id: "updates", label: "Updates" },
                            { id: "wallpaper", label: "Wallpaper" },
                            { id: "about", label: "About" },
                            { id: "system", label: "System Settings" }
                        ]
                        Rectangle {
                            Layout.fillWidth: true
                            height: 42; radius: 5
                            color: root.page === modelData.id ? "#a9ddf5" : "#1d4a66"
                            Text {
                                anchors.fill: parent; anchors.leftMargin: 12; verticalAlignment: Text.AlignVCenter
                                text: modelData.label
                                color: root.page === modelData.id ? "#0f2b3d" : "#fff7ed"
                                font.pixelSize: 14; font.bold: root.page === modelData.id
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: {
                                    if (modelData.id === "updates") root.send("updates", "")
                                    else if (modelData.id === "wallpaper") root.send("wallpaper", "")
                                    else if (modelData.id === "system") root.send("system-settings", "")
                                    else root.page = modelData.id
                                }
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 40; radius: 4; color: "#f2762e"
                        Text { anchors.centerIn: parent; text: "OPEN MODE PICKER"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 11 }
                        MouseArea { anchors.fill: parent; onClicked: root.send("mode", "") }
                    }
                }
            }

            // Main page.
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 26
                    spacing: 16

                    Text {
                        text: root.page === "appearance" ? "Appearance"
                            : root.page === "night" ? "Night Light"
                            : root.page === "about" ? "About" : "Settings"
                        color: "#ffb27a"; font.pixelSize: 28; font.bold: true
                    }
                    Rectangle { Layout.fillWidth: true; height: 2; color: "#f2762e"; opacity: 0.6 }

                    // Appearance page.
                    ColumnLayout {
                        visible: root.page === "appearance"
                        spacing: 12
                        Text { text: "Colour scheme: " + root.appData.appearance; color: "#fff7ed"; font.pixelSize: 15 }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 170; height: 46; radius: 6
                                color: root.appData.appearance === "ember" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "EMBER"; color: root.appData.appearance === "ember" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.send("appearance", "ember") }
                            }
                            Rectangle {
                                width: 170; height: 46; radius: 6
                                color: root.appData.appearance === "breeze" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "BREEZE DARK"; color: root.appData.appearance === "breeze" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.send("appearance", "breeze") }
                            }
                        }
                        Text { text: "Flair Settings stores the choice and applies the Plasma colour scheme."; color: "#b9d2e0"; font.pixelSize: 12 }
                    }

                    // Night Light page.
                    ColumnLayout {
                        visible: root.page === "night"
                        spacing: 12
                        Text { text: "KWin Night Color: " + root.appData.night; color: "#fff7ed"; font.pixelSize: 15 }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 130; height: 44; radius: 6; color: "#f2762e"
                                Text { anchors.centerIn: parent; text: "NIGHT ON"; color: "#0f2b3d"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.send("night", "on") }
                            }
                            Rectangle {
                                width: 130; height: 44; radius: 6; color: "#1d4a66"; border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "NIGHT OFF"; color: "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.send("night", "off") }
                            }
                        }
                    }

                    // About page.
                    ColumnLayout {
                        visible: root.page === "about"
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: root.appData.about
                            color: "#fff7ed"; font.pixelSize: 14; font.family: "monospace"
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            text: "Desktop profile: " + root.appData.profile
                            color: "#b9d2e0"; font.pixelSize: 13
                        }
                    }

                    Item { Layout.fillHeight: true }
                    Text {
                        text: "Flair Settings 0.2.0 -- other pages remain in KDE System Settings during the transition."
                        color: "#b9d2e0"; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }
                }
            }
        }
    }
}
