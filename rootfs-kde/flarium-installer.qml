// flarium-installer.qml -- cage installer wizard (docs/installer.md).
// Solid Ember, sidebar steps, one window and nothing behind it.
// Prototype: collects choices and prints them as JSON on Finish
// (FLARIUM_INSTALL_CHOICES); the disk/copy/user actions land with the
// small-base image. Run: cage -- flarium-installer --window
import QtQuick 2.15
import QtQuick.Window 2.15

Window {
    id: root
    visible: true
    width: 1280; height: 800
    title: "Install FlairiumOS Ember"
    color: "#14100d"
    property int step: 0
    property string desktop: "mobile"
    property var runtimes: ({android: true, windows: false, macos: false})
    property var steps: [
        {label: "Prepare to install", desc: "disk prep",
         title: "Prepare to install",
         sub: "Pick a disk. We check it before anything is erased."},
        {label: "Copy to disk", desc: "base system",
         title: "Copy to disk",
         sub: "Base system first. Big payloads ride on the medium, hash-checked."},
        {label: "Make it yours", desc: "user initiation",
         title: "Make it yours",
         sub: "Sign in later with Autek, or just make a local user now."},
        {label: "Choose your desktop", desc: "Mobile · Light · Full",
         title: "Choose your desktop",
         sub: "Installed onto the disk now — from the medium if bundled, else downloaded."},
        {label: "Runtimes", desc: "Android · Windows · macOS",
         title: "Runtimes",
         sub: "Which app worlds should this machine speak?"}]

    Rectangle { // sidebar
        width: 330; height: parent.height; color: "#1a130e"
        Rectangle { x: 330; width: 4; height: parent.height; color: "#ff7a1a" }
        Text { x: 34; y: 36; text: "FlairiumOS"; color: "#fff1dc"
               font.pixelSize: 34; font.italic: true }
        Text { x: 36; y: 82; text: "Ember installer"; color: "#ffb042"
               font.pixelSize: 17 }
        Column {
            x: 22; y: 140; spacing: 10
            Repeater {
                model: root.steps
                Rectangle {
                    width: 286; height: 82; radius: 16
                    color: index === root.step ? "#2e2218" : "transparent"
                    border.color: index === root.step ? "#ff7a1a" : "transparent"
                    border.width: 2
                    Rectangle {
                        x: 16; y: 20; width: 36; height: 36; radius: 18
                        color: index < root.step ? "#7ed38c"
                             : index === root.step ? "#ff7a1a" : "#5a4837"
                        Text { anchors.centerIn: parent
                               text: index < root.step ? "✓" : (index + 1)
                               color: "#14100d"; font.bold: true; font.pixelSize: 18 }
                    }
                    Text { x: 68; y: 14; text: modelData.label
                           color: "#fff1dc"; font.pixelSize: 20
                           font.bold: index === root.step }
                    Text { x: 68; y: 44; text: modelData.desc
                           color: "#c4aa91"; font.pixelSize: 15 }
                }
            }
        }
        Text { x: 34; y: parent.height - 76
               text: "Single window · cage\nNo desktop behind this."
               color: "#c4aa91"; font.pixelSize: 15; lineHeight: 1.5 }
    }

    Text { x: 390; y: 44; text: root.steps[root.step].title
           color: "#fff1dc"; font.pixelSize: 42; font.bold: true }
    Text { x: 392; y: 102; text: root.steps[root.step].sub
           color: "#ffb042"; font.pixelSize: 21 }
    Rectangle { x: 390; y: 146; width: 830; height: 2; color: "#5c4028" }

    // Step bodies are intentionally plain cards/fields: solid Ember,
    // no glass, no shared template with the desktop apps.
    Loader {
        x: 390; y: 178; width: 830; height: 480
        sourceComponent: [preparePage, copyPage, userPage,
                          desktopPage, runtimesPage][root.step]
    }
    Component { id: preparePage
        Column { spacing: 22
            Card { title: "Internal disk  ·  238 GB"; selected: true
                   desc: "NVMe SSD — EmberKen, battery and network checks passed." }
            Card { title: "USB stick  ·  31 GB"
                   desc: "This is the installer medium. It cannot be the target." }
            Rectangle { width: 830; height: 150; radius: 18
                        color: "#361c12"; border.color: "#ff6b5a"; border.width: 2
                Text { x: 30; y: 24; text: "⚠  This erases the selected disk"
                       color: "#ffbea0"; font.pixelSize: 24; font.bold: true }
                Text { x: 30; y: 68; width: 760; wrapMode: Text.Wrap
                       color: "#fff1dc"; font.pixelSize: 19; lineHeight: 1.4
                       text: "A 512 MB Ember boot partition + one FlairiumOS system partition will be created. Whole-disk today, and it says so plainly." } }
        } }
    Component { id: copyPage
        Column { spacing: 26
            Text { text: "Copying base system  ·  1.4 GB of 2.3 GB"
                   color: "#c4aa91"; font.pixelSize: 18 }
            Rectangle { width: 830; height: 26; radius: 13; color: "#34261a"
                Rectangle { width: 515; height: 26; radius: 13; color: "#ff7a1a" } }
            Text { color: "#fff1dc"; font.pixelSize: 22; lineHeight: 1.9
                   text: "✓  Partition + format\n✓  EmberKen kernel + boot\n●  Base system (cage + AirCake)\n●  Payloads on medium verified" }
            Text { width: 830; wrapMode: Text.Wrap; color: "#c4aa91"
                   font.pixelSize: 18; lineHeight: 1.4
                   text: "Large .airp payloads sit in payloads/ on the medium with a manifest (name, size, SHA-256, chunks) and install offline in later steps." }
        } }
    Component { id: userPage
        Column { spacing: 24
            Row { spacing: 20
                Card { width: 405; title: "Local account"; selected: true
                       desc: "Works offline. The default today." }
                Card { width: 405; title: "Autek account"
                       desc: "Sync + sign-in. Coming later, never required." } }
            Row { spacing: 20
                Field { id: username; label: "Username"; value: "alyshia"
                        hint: "lowercase letters, numbers, - and _" }
                Field { label: "Display name"; value: "Alyshia"
                        hint: "shown on the lock screen + menus" } }
            Row { spacing: 20
                Field { label: "Password"; value: ""; echo: true
                        hint: "empty = no password" }
                Field { label: "Confirm password"; value: ""; echo: true
                        hint: "leave both empty for none" } }
        } }
    Component { id: desktopPage
        Column { spacing: 20
            Row { spacing: 20
                Card { width: 405; height: 170; title: "Mobile"
                       selected: root.desktop === "mobile"
                       desc: "Plasma Mobile phone shell. ~1.0–1.6 GB, on medium."
                       onClicked: root.desktop = "mobile" }
                Card { width: 405; height: 170; title: "Light"
                       selected: root.desktop === "light"
                       desc: "Xfce, same apps, lighter. ~300–600 MB, on medium."
                       onClicked: root.desktop = "light" } }
            Row { spacing: 20
                Card { width: 405; height: 170; title: "Full"
                       selected: root.desktop === "full"
                       desc: "KDE Plasma desktop. ~1.2–1.8 GB, download."
                       onClicked: root.desktop = "full" }
                Card { width: 405; height: 170; title: "Minimal"
                       selected: root.desktop === "minimal"
                       desc: "Text-only TUI desktop. Almost no size."
                       onClicked: root.desktop = "minimal" } }
        } }
    Component { id: runtimesPage
        Column { spacing: 16
            Card { title: "AirPacket  .airp"; selected: true
                   desc: "Native FlairiumOS apps. Always on." }
            Card { title: "Android apps  (ART)"; selected: root.runtimes.android
                   desc: "Bundled android-runtime payload. Installs offline; .apk handler registered."
                   onClicked: root.runtimes = {android: !root.runtimes.android,
                       windows: root.runtimes.windows, macos: root.runtimes.macos} }
            Card { title: "Windows apps"; selected: root.runtimes.windows
                   desc: "Wine / Proton path. Real, can be slow. Large payload."
                   onClicked: root.runtimes = {android: root.runtimes.android,
                       windows: !root.runtimes.windows, macos: root.runtimes.macos} }
            Card { title: "macOS apps"; selected: root.runtimes.macos
                   desc: "Darling study build. Partial — some apps, not all."
                   onClicked: root.runtimes = {android: root.runtimes.android,
                       windows: root.runtimes.windows, macos: !root.runtimes.macos} }
        } }

    component Card: Rectangle {
        property string title; property string desc
        property bool selected: false
        signal clicked()
        width: 830; height: 104; radius: 18
        color: selected ? "#2e2218" : "#221a14"
        border.color: selected ? "#ff7a1a" : "#5c4028"
        border.width: selected ? 3 : 2
        Text { x: 24; y: 18; text: parent.title; color: "#fff1dc"
               font.pixelSize: 24; font.bold: true }
        Text { x: 24; y: 56; width: parent.width - 60; wrapMode: Text.Wrap
               text: parent.desc; color: "#c4aa91"; font.pixelSize: 18 }
        MouseArea { anchors.fill: parent; onClicked: parent.clicked() }
    }
    component Field: Column {
        property string label; property string value
        property string hint; property bool echo: false
        width: 405; spacing: 8
        Text { text: label; color: "#fff1dc"; font.bold: true; font.pixelSize: 18 }
        Rectangle { width: 405; height: 56; radius: 12; color: "#100c0a"
                    border.color: "#5c4028"; border.width: 2
            TextInput { anchors.fill: parent; anchors.margins: 16
                        text: value; color: "#fff1dc"; font.pixelSize: 21
                        echoMode: echo ? TextInput.Password : TextInput.Normal } }
        Text { text: hint; color: "#c4aa91"; font.pixelSize: 15 }
    }

    Rectangle { // Back
        visible: root.step > 0
        x: 390; y: 706; width: 120; height: 54; radius: 14
        color: "#221a14"; border.color: "#5c4028"; border.width: 2
        Text { anchors.centerIn: parent; text: "← Back"; color: "#fff1dc"
               font.pixelSize: 20; font.bold: true }
        MouseArea { anchors.fill: parent; onClicked: root.step-- }
    }
    Rectangle { // Next / Finish
        x: 940; y: 706; width: 280; height: 54; radius: 14; color: "#ff7a1a"
        Text { anchors.centerIn: parent; color: "#14100d"
               font.pixelSize: 21; font.bold: true
               text: ["Prepare disk →", "Continue →", "Continue →",
                      "Install desktop →", "Finish & reboot →"][root.step] }
        MouseArea { anchors.fill: parent; onClicked: {
            if (root.step < 4) root.step++
            else console.log("FLARIUM_INSTALL_CHOICES " + JSON.stringify(
                {desktop: root.desktop, runtimes: root.runtimes}))
        } }
    }
}
