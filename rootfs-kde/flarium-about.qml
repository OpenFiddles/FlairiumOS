// About Flarium -- the window /usr/local/bin/flarium-about opens.
//
// It is a Plasma applet, drawn by the same toolkit as the desktop and shown in
// its own window by plasmawindowed: the image has no plain QML runner, and this
// needs no package that is not already there for Plasma.
//
// The text is not typed in here: flarium-about takes the block from
// /etc/flarium-build, which the image build writes, and puts it in place of
// @FLARIUM_BLOCK@ in the copy of this file the window loads.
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
    // flarium-about puts this build's block here, from /etc/flarium-build.
    property string block: @FLARIUM_BLOCK@

    fullRepresentation: Rectangle {
        implicitWidth: 560
        implicitHeight: 330
        color: "#14364e"

        Rectangle {
            anchors.fill: parent
            anchors.margins: 1
            color: "transparent"
            border.color: "#a9ddf5"
            border.width: 1
        }

        Column {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 10

            Text {
                text: "FlariumOS"
                color: "#ffb27a"
                font.pixelSize: 30
                font.bold: true
            }

            Text {
                text: "About this build"
                color: "#fff7ed"
                font.pixelSize: 14
                opacity: 0.85
            }

            Rectangle {
                width: parent.width
                height: 2
                color: "#f2762e"
                opacity: 0.7
            }

            Text {
                width: parent.width
                text: root.block
                color: "#fff7ed"
                font.pixelSize: 14
                font.family: "monospace"
                lineHeight: 1.15
            }

            Text {
                text: "FlariumOS is built from Alpine Linux, KDE Plasma 6 and Plymouth."
                color: "#b9d2e0"
                font.pixelSize: 12
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }
    }
}
