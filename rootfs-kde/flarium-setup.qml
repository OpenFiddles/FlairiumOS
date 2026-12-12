// Flarium System Setup -- the window flarium-setup-window opens.
//
// Same pattern as flarium-about: a Plasma applet drawn by the desktop's
// own toolkit (KWin + Plasma) and shown in its own window by
// plasmawindowed, so it needs no package that is not already there for
// Plasma. The Rust flarium-setup binary is the backend; this window is
// the graphical front end on Plasma, the ratatui TUI stays for
// Minimal/tty.
//
// Look: solid Ember -- dark ink, ember orange, flat cards. No liquid
// glass, no translucency (Alyshia, 2026-12-12).
//
// Data is not typed in here: flarium-setup-window gathers the current
// mode, installed profile packages and system summary and puts them in
// place of @FLARIUM_DATA@ in the copy of this file the window loads.
// Clicking a card (or pressing 1-4) writes the choice to @CHOICE_FILE@
// via the Plasma executable data engine and closes the window; the
// launcher then runs the backend in Konsole so apk/aircake output and
// the doas password prompt are visible. Esc cancels. A choice is
// taken once: the second click cannot queue a second switch.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as Plasma5Support

PlasmoidItem {
    id: root

    preferredRepresentation: fullRepresentation
    implicitWidth: 780
    implicitHeight: 860
    Layout.minimumWidth: 780
    Layout.minimumHeight: 860

    property var setupData: @FLARIUM_DATA@
    property string choiceFile: "@CHOICE_FILE@"
    property bool chosen: false
    property string chosenLabel: ""
    property var runtimeOn: ({})
    Component.onCompleted: {
        var m = {};
        var rts = root.setupData.runtimes || [];
        for (var i = 0; i < rts.length; i++)
            m[rts[i].id] = !!rts[i].on;
        root.runtimeOn = m;
    }
    function runtimesCsv() {
        var out = ["airpacket"];
        var rts = root.setupData.runtimes || [];
        for (var i = 0; i < rts.length; i++)
            if (rts[i].id !== "airpacket" && root.runtimeOn[rts[i].id])
                out.push(rts[i].id);
        return out.join(",");
    }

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

    function choose(choice, label) {
        if (root.chosen)
            return;
        root.chosen = true;
        root.chosenLabel = label || choice;
        // Record the choice for the launcher, then close this window.
        // pkill matches only this applet's plasmawindowed process.
        executable.exec("sh -c 'printf %s " + choice + "|" + root.runtimesCsv() + " > " + root.choiceFile
                        + "; pkill -f org.flarium.setup'");
    }

    fullRepresentation: Rectangle {
        id: page
        implicitWidth: 780
        implicitHeight: 860
        color: "#140d0b"
        focus: true
        Keys.onPressed: function (event) {
            var modes = root.setupData.modes;
            if (event.key === Qt.Key_Escape) {
                root.choose("cancel", "cancelled");
            } else if (event.key >= Qt.Key_1 && event.key <= Qt.Key_4) {
                var m = modes[event.key - Qt.Key_1];
                if (m)
                    root.choose(m.id, m.label);
            } else if (event.key === Qt.Key_R) {
                root.choose("rerun", "first-boot setup");
            } else {
                return;
            }
            event.accepted = true;
        }

        Rectangle {
            anchors.fill: parent
            anchors.margins: 1
            color: "transparent"
            border.color: "#e8622c"
            border.width: 2
        }

        Column {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 12

            Row {
                spacing: 14
                Rectangle {
                    width: 46
                    height: 46
                    radius: 23
                    color: "#e8622c"
                    Text {
                        anchors.centerIn: parent
                        text: "F"
                        color: "#140d0b"
                        font.pixelSize: 26
                        font.bold: true
                    }
                }
                Column {
                    spacing: 1
                    Text {
                        text: "FlairiumOS"
                        color: "#ffa15c"
                        font.pixelSize: 32
                        font.bold: true
                    }
                    Text {
                        text: "System Setup — Ember desktop mode"
                        color: "#f3e7df"
                        font.pixelSize: 15
                    }
                }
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
                height: 3
                color: "#e8622c"
            }

            Repeater {
                model: root.setupData.modes
                delegate: Rectangle {
                    id: card
                    readonly property bool isCurrent: modelData.id === root.setupData.current
                    width: parent.width
                    height: 78
                    radius: 8
                    color: mouse.pressed ? "#4a2a18"
                         : mouse.containsMouse || card.activeFocus ? "#3a2418"
                         : isCurrent ? "#33200f" : "#241a16"
                    border.color: isCurrent || mouse.containsMouse || card.activeFocus
                                  ? "#e8622c" : "#4a3428"
                    border.width: isCurrent ? 2 : 1
                    activeFocusOnTab: true
                    Accessible.role: Accessible.Button
                    Accessible.name: modelData.label + " desktop mode"
                                     + (isCurrent ? ", current" : "")
                    Accessible.description: modelData.desc
                    Keys.onReturnPressed: root.choose(modelData.id, modelData.label)
                    Keys.onSpacePressed: root.choose(modelData.id, modelData.label)

                    Row {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 14
                        Rectangle {
                            width: 48
                            height: 48
                            radius: 24
                            anchors.verticalCenter: parent.verticalCenter
                            color: card.isCurrent ? "#e8622c" : "#3a2418"
                            border.color: "#e8622c"
                            border.width: 1
                            Text {
                                anchors.centerIn: parent
                                text: modelData.glyph || modelData.label.charAt(0)
                                color: card.isCurrent ? "#140d0b" : "#ffa15c"
                                font.pixelSize: 22
                                font.bold: true
                            }
                        }
                        Column {
                            width: parent.width - 62 - statePill.width - 28
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 3
                            Text {
                                text: modelData.label
                                      + "   " + (index + 1)
                                color: "#ffa15c"
                                font.pixelSize: 18
                                font.bold: true
                            }
                            Text {
                                text: modelData.desc
                                color: "#f3e7df"
                                font.pixelSize: 13
                                width: parent.width
                                wrapMode: Text.WordWrap
                            }
                        }
                        Rectangle {
                            id: statePill
                            anchors.verticalCenter: parent.verticalCenter
                            width: stateText.implicitWidth + 20
                            height: 26
                            radius: 13
                            color: card.isCurrent ? "#e8622c" : "#140d0b"
                            border.color: "#e8622c"
                            border.width: 1
                            Text {
                                id: stateText
                                anchors.centerIn: parent
                                text: card.isCurrent ? "current" : modelData.state
                                color: card.isCurrent ? "#140d0b" : "#ffa15c"
                                font.pixelSize: 11
                                font.bold: true
                            }
                        }
                    }
                    MouseArea {
                        id: mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.choose(modelData.id, modelData.label)
                    }
                }
            }


            Text {
                text: "App runtimes — toggle, then Apply or pick a mode above"
                color: "#ffa15c"
                font.pixelSize: 15
                font.bold: true
            }
            Grid {
                columns: 2
                spacing: 10
                width: parent.width
                Repeater {
                    model: root.setupData.runtimes
                    delegate: Rectangle {
                        id: rtCard
                        readonly property bool isOn: !!root.runtimeOn[modelData.id]
                        width: (parent.width - 10) / 2
                        height: 76
                        radius: 8
                        color: rtCard.isOn ? "#33200f" : "#241a16"
                        border.color: rtCard.isOn ? "#e8622c" : "#4a3428"
                        border.width: rtCard.isOn ? 2 : 1
                        opacity: modelData.locked ? 0.85 : 1
                        Column {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 2
                            Row {
                                spacing: 8
                                Rectangle {
                                    width: 26; height: 26; radius: 13
                                    color: rtCard.isOn ? "#e8622c" : "#3a2418"
                                    border.color: "#e8622c"; border.width: 1
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.glyph
                                        color: rtCard.isOn ? "#140d0b" : "#ffa15c"
                                        font.pixelSize: 13; font.bold: true
                                    }
                                }
                                Text {
                                    text: modelData.label
                                    color: "#ffa15c"; font.pixelSize: 15; font.bold: true
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                                Text {
                                    text: rtCard.isOn ? "ON" : "OFF"
                                    color: rtCard.isOn ? "#e8622c" : "#b0968a"
                                    font.pixelSize: 11; font.bold: true
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                            Text {
                                text: modelData.desc
                                color: "#f3e7df"; font.pixelSize: 11
                                width: parent.width; wrapMode: Text.WordWrap
                            }
                            Text {
                                text: modelData.state
                                color: "#b0968a"; font.pixelSize: 10
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            enabled: !modelData.locked
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                var m = root.runtimeOn;
                                m[modelData.id] = !m[modelData.id];
                                root.runtimeOn = m;
                                root.runtimeOnChanged();
                            }
                        }
                    }
                }
            }
            Rectangle {
                width: parent.width
                height: 44
                radius: 8
                color: applyMouse.pressed ? "#4a2a18"
                     : applyMouse.containsMouse ? "#3a2418" : "#241a16"
                border.color: "#e8622c"
                border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "Apply runtimes"
                    color: "#ffa15c"; font.pixelSize: 14; font.bold: true
                }
                MouseArea {
                    id: applyMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.choose("runtimes", "app runtimes")
                }
            }

            Rectangle {
                id: rerunCard
                width: parent.width
                height: 48
                radius: 8
                color: rerunMouse.pressed ? "#4a2a18"
                     : rerunMouse.containsMouse ? "#3a2418" : "#241a16"
                border.color: rerunMouse.containsMouse ? "#e8622c" : "#4a3428"
                border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "Re-run first-boot setup   (R)"
                    color: "#f3e7df"
                    font.pixelSize: 14
                    font.bold: true
                }
                MouseArea {
                    id: rerunMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.choose("rerun", "first-boot setup")
                }
            }

            Text {
                text: root.chosen
                      ? "Opening " + root.chosenLabel + " in Konsole…"
                      : "Click a card or press 1–4. Switching installs what the new mode needs first; if that fails, the current mode stays. The new desktop starts at the next session. Esc cancels."
                color: root.chosen ? "#ffa15c" : "#b0968a"
                font.pixelSize: 12
                font.bold: root.chosen
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }
    }
}
