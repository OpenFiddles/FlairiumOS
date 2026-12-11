// About Flarium -- the window /usr/local/bin/flarium-about opens.
//
// flarium-about copies this file and puts this build's version block in place of
// the placeholder, so the text on screen comes from /etc/flarium-build and never
// from a string typed in here.
import QtQuick

Rectangle {
    id: root
    width: 560
    height: 330
    color: "#241a16"

    property string block: @FLARIUM_BLOCK@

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
            text: root.block
            color: "#f3e7df"
            font.pixelSize: 14
            font.family: "monospace"
            lineHeight: 1.15
        }

        Item { width: 1; height: 1 }

        Text {
            text: "FlariumOS is built from Alpine Linux, KDE Plasma 6 and Plymouth."
            color: "#b0968a"
            font.pixelSize: 12
            width: parent.width
            wrapMode: Text.WordWrap
        }
    }
}
