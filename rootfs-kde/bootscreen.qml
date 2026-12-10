// Flarium boot screen.
//
// Shown from the moment the display server is up until Plasma has drawn its
// own desktop, so a boot does not sit on plain console text. It is drawn by
// qmlscene-qt5, which is already in the rootfs with Plasma, so no extra
// package is needed.
//
// The root is an Item, not a Window: qmlscene draws only an Item root, and the
// window it makes covers the screen at 0,0.
//
// The window is four pixels shorter than the screen on purpose. flarium-wait-plasma
// reads the last row through X to see when Plasma has painted the desktop, and
// closes this screen then; the strip sits under the panel and is not visible.
import QtQuick 2.15
import QtQuick.Window 2.15

Item {
    id: screen

    x: 0
    y: 0
    width: Screen.width
    height: Screen.height - 4

    Rectangle {
        anchors.fill: parent
        color: "#0b0f14"
    }

    Column {
        anchors.centerIn: parent
        spacing: 16

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "FLARIUM"
            color: "#e8eef5"
            font.family: "DejaVu Sans"
            font.pixelSize: 36
            font.letterSpacing: 9
        }

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 64
            height: 2
            radius: 1
            color: "#3fd39b"
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Starting Plasma..."
            color: "#93a4b8"
            font.family: "DejaVu Sans"
            font.pixelSize: 16
        }
    }
}
