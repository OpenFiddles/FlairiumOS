// Flarium System Setup -- the window flarium-setup-window opens.
//
// Same pattern as flarium-about: a Plasma applet drawn by the desktop's
// own toolkit (KWin + Plasma) and shown in its own window by
// plasmawindowed, so it needs no package that is not already there for
// Plasma. The Rust flarium-setup binary is the backend; this window is
// the graphical front end on Plasma, the ratatui TUI stays for
// Minimal/tty.
//
// Data is not typed in here: flarium-setup-window gathers the current
// mode, installed profile packages and system summary and puts them in
// place of @FLARIUM_DATA@ in the copy of this file the window loads.
// Clicking a card writes the choice to @CHOICE_FILE@ (via the Plasma
// executable data engine) and closes the window; the launcher then runs
// the backend in Konsole so apk/aircake output and the doas password
// prompt are visible.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as Plasma5Support

PlasmoidItem {
    id: root

    preferredRepresentation: fullRepresentation
    implicitWidth: 780
    implicitHeight: 600
    Layout.minimumWidth: 780
    Layout.minimumHeight: 600

    property var setupData: @FLARIUM_DATA@
    property string choiceFile: "@CHOICE_FILE@"

    Plasma5Support.DataSource {
        id: executable
        engine: "executable"
        connectedSources: []
        onNewData: function (sourceName, data) {
            disconnectSource(sourceName);
        }
        function exec(cmd) {
            connectSource(cmd);
        }
    }

    function choose(choice) {
        // Record the choice for the launcher, then close this window.
        // pkill matches only this applet's plasmawindowed process.
        executable.exec("sh -c 'printf %s " + choice + " > " + root.choiceFile
                        + "; pkill -f org.flarium.setup'");
    }

    fullRepresentation: Rectangle {
        implicitWidth: 780
        implicitHeight: 600
        color: "#241a16"

        Rectangle {
            anchors.fill: parent
            anchors.margins: 1
            color: "transparent"
            border.color: "#e8622c"
            border.width: 1
        }

        Column {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 12

            Text {
                text: "FLARIUM"
                color: "#ffa15c"
                font.pixelSize: 34
                font.bold: true
            }
            Text {
                text: "System Setup — desktop mode"
                color: "#f3e7df"
                font.pixelSize: 16
            }
            Text {
                text: root.setupData.summary
                color: "#b0968a"
                font.pixelSize: 12
                width: parent.width
                wrapMode: Text.WordWrap
            }
            Rectangle {
                width: parent.width
                height: 2
                color: "#e8622c"
                opacity: 0.7
            }

            Repeater {
                model: root.setupData.modes
                delegate: Rectangle {
                    width: parent.width
                    height: 72
                    radius: 10
                    color: modelData.id === root.setupData.current ? "#3a2418" : "#2d1e17"
                    border.color: modelData.id === root.setupData.current ? "#e8622c" : "#4a3428"
                    border.width: modelData.id === root.setupData.current ? 2 : 1

                    Column {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 3
                        Text {
                            text: modelData.label
                                  + (modelData.id === root.setupData.current ? "   * current" : "")
                                  + "    [" + modelData.state + "]"
                            color: "#ffa15c"
                            font.pixelSize: 17
                            font.bold: true
                        }
                        Text {
                            text: modelData.desc
                            color: "#f3e7df"
                            font.pixelSize: 13
                            opacity: 0.9
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.choose(modelData.id)
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 48
                radius: 10
                color: "#2d1e17"
                border.color: "#4a3428"
                border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "Re-run first-boot setup"
                    color: "#f3e7df"
                    font.pixelSize: 14
                    font.bold: true
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.choose("rerun")
                }
            }

            Text {
                text: "Switching installs what the new mode needs first; if that fails, the current mode stays. The new desktop starts at the next session."
                color: "#b0968a"
                font.pixelSize: 11
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }
    }
}
