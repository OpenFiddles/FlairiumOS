// About Flarium -- the window /usr/local/bin/flarium-about opens.
//
// It is a Plasma applet, drawn by the same toolkit as the desktop and shown in
// its own window by plasmawindowed: the image has no plain QML runner, and this
// needs no package that is not already there for Plasma.
//
// The text is not in this file. flarium-about writes the block that
// /etc/flarium-build holds to /run/flarium/about.txt before the window opens,
// and the applet reads that file, so what is on screen is this build's values.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root

    preferredRepresentation: fullRepresentation

    // The window plasmawindowed opens takes its size from the applet.
    implicitWidth: 560
    implicitHeight: 330
    Layout.minimumWidth: 560
    Layout.minimumHeight: 330
    property string block: ""
    property string problem: ""

    function load() {
        var request = new XMLHttpRequest();
        request.open("GET", "file:///run/flarium/about.txt");
        request.onreadystatechange = function () {
            if (request.readyState !== XMLHttpRequest.DONE) {
                return;
            }
            if (request.status === 0 || request.status === 200) {
                root.block = request.responseText.replace(/\s+$/, "");
            } else {
                root.problem = "cannot read /run/flarium/about.txt (status " + request.status + ")";
            }
        };
        request.send();
    }

    Component.onCompleted: load()

    fullRepresentation: Rectangle {
        implicitWidth: 560
        implicitHeight: 330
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
            spacing: 10

            Text {
                text: "FlariumOS"
                color: "#ffa15c"
                font.pixelSize: 30
                font.bold: true
            }

            Text {
                text: "About this build"
                color: "#f3e7df"
                font.pixelSize: 14
                opacity: 0.85
            }

            Rectangle {
                width: parent.width
                height: 2
                color: "#e8622c"
                opacity: 0.7
            }

            Text {
                width: parent.width
                text: root.problem !== "" ? root.problem : root.block
                color: root.problem !== "" ? "#ff5c5c" : "#f3e7df"
                font.pixelSize: 14
                font.family: "monospace"
                lineHeight: 1.15
            }

            Text {
                text: "FlariumOS is built from Alpine Linux, KDE Plasma 6 and Plymouth."
                color: "#b0968a"
                font.pixelSize: 12
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }
    }
}
