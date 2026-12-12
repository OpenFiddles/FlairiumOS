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
    color: "#0f2b3d"
    // Preset 1 boot stamp on the whole wizard: 1.06 -> 1 spring.
    property real stampScale: 1.06
    Component.onCompleted: stampAnim.start()
    SpringAnimation { id: stampAnim; target: root; property: "stampScale"
        to: 1.0; spring: 4.2; damping: 0.38; epsilon: 0.0005 }
    property int step: 0
    property int stepDir: 1
    onStepChanged: { contentSlide.restart() }
    property string desktop: "mobile"
    property var runtimes: ({android: true, windows: false, macos: false})
    property string language: "en_US.UTF-8"
    property string keyboard: "us"
    property string hostname: "flarium"
    property string timezone: "America/Chicago"
    property string mirror: "https://dl-cdn.alpinelinux.org/alpine/v3.22"
    property string partition: "guided-whole-disk"
    property string bootloader: "grub-efi"
    property var steps: [
        {label: "Language", desc: "locale · keyboard · timezone",
         title: "Language & keyboard",
         sub: "Debian-installer basics, Ember style. Change any of it later."},
        {label: "Network", desc: "ethernet · wifi · mirror",
         title: "Network",
         sub: "Wired DHCP just works. Wifi password is asked on the device, never stored."},
        {label: "Prepare to install", desc: "disk · guided / manual",
         title: "Prepare to install",
         sub: "Pick a disk. We check it before anything is erased."},
        {label: "Copy to disk", desc: "base system",
         title: "Copy to disk",
         sub: "Base system first. Big payloads ride on the medium, hash-checked."},
        {label: "Make it yours", desc: "hostname · root · user",
         title: "Make it yours",
         sub: "Sign in later with Autek, or just make a local user now."},
        {label: "Desktop & software", desc: "Mobile · Light · Full · apps",
         title: "Choose your desktop",
         sub: "Installed onto the disk now — from the medium if bundled, else downloaded."},
        {label: "Runtimes", desc: "Android · Windows · macOS",
         title: "Runtimes",
         sub: "Which app worlds should this machine speak?"},
        {label: "Finish", desc: "bootloader · reboot",
         title: "Bootloader & finish",
         sub: "GRUB on the EFI partition, then reboot into your desktop."}]

    Rectangle { // sidebar
        width: 330; height: parent.height; color: "#0f2b3d"
        Rectangle { x: 330; width: 4; height: parent.height; color: "#f2762e" }
        Text { x: 34; y: 36; text: "FlairiumOS"; color: "#fff7ed"
               font.pixelSize: 34; font.italic: true }
        Text { x: 36; y: 82; text: "Ember installer"; color: "#ffb27a"
               font.pixelSize: 17 }
        // Flarium Motion preset 8: indicator springs between steps
        // (spring 3.2 / damping 0.34, FlariumMotionPresets.qml).
        Rectangle {
            x: 22; width: 6; height: 62; radius: 3; color: "#f2762e"; z: 2
            y: 132 + root.step * 68
            Behavior on y { SpringAnimation { spring: 3.2; damping: 0.34; epsilon: 0.001 } }
        }
        Column {
            x: 22; y: 132; spacing: 6
            Repeater {
                model: root.steps
                Rectangle {
                    width: 286; height: 62; radius: 16
                    color: index === root.step ? "#14364e" : "transparent"
                    border.color: index === root.step ? "#a9ddf5" : "transparent"
                    border.width: 2
                    Rectangle {
                        x: 16; y: 20; width: 36; height: 36; radius: 18
                        color: index < root.step ? "#7ed38c"
                             : index === root.step ? "#f2762e" : "#2a5a7a"
                        Text { anchors.centerIn: parent
                               text: index < root.step ? "✓" : (index + 1)
                               color: "#0f2b3d"; font.bold: true; font.pixelSize: 18 }
                    }
                    Text { x: 68; y: 14; text: modelData.label
                           color: "#fff7ed"; font.pixelSize: 20
                           font.bold: index === root.step }
                    Text { x: 68; y: 36; text: modelData.desc
                           color: "#ffb27a"; font.pixelSize: 15 }
                }
            }
        }
        Text { x: 34; y: parent.height - 76
               text: "Single window · cage\nNo desktop behind this."
               color: "#ffb27a"; font.pixelSize: 15; lineHeight: 1.5 }
    }

    Text { x: 390; y: 44; text: root.steps[root.step].title
           color: "#fff7ed"; font.pixelSize: 42; font.bold: true }
    Text { x: 392; y: 102; text: root.steps[root.step].sub
           color: "#ffb27a"; font.pixelSize: 21 }
    Rectangle { x: 390; y: 146; width: 830; height: 2; color: "#2a5a7a" }

    // Step bodies are intentionally plain cards/fields: solid OpenFiddles,
    // no glass, no shared template with the desktop apps.
    // Preset 8 card slide: from +64px (forward) / -64px (back), spring
    // settle, fade in. Interruptible: changing step restarts from the
    // current offset via the spring, never jumps.
    Item {
        id: contentWrap
        x: 390; y: 178; width: 830; height: 480
        property real slideX: 0
        scale: root.stampScale
        transformOrigin: Item.Center
        transform: Translate { x: contentWrap.slideX }
        SpringAnimation { id: contentSlide; target: contentWrap
            property: "slideX"; from: 64 * root.stepDir; to: 0
            spring: 3.2; damping: 0.34; epsilon: 0.001 }
        NumberAnimation on opacity { id: contentFade; from: 0.25; to: 1
            duration: 220; easing.type: Easing.OutCubic }
    Loader {
        anchors.fill: parent
        sourceComponent: [languagePage, networkPage, preparePage, copyPage,
                          userPage, desktopPage, runtimesPage,
                          finishPage][root.step]
    }
    }

    Component { id: languagePage
        Column { spacing: 20
            Card { title: "English (US)  ·  en_US.UTF-8"; selected: true
                   desc: "More locales install from the mirror; this is the default." }
            Row { spacing: 20
                Field { label: "Keyboard layout"; value: "us"
                        hint: "us, uk, de, fr, es…" }
                Field { label: "Timezone"; value: "America/Chicago"
                        hint: "clock syncs over network when online" } }
            Card { title: "Clock: network time on"
                   desc: "Hardware clock stays UTC, like Debian. No dual-boot clock fights." }
        } }
    Component { id: networkPage
        Column { spacing: 20
            Card { title: "Wired ethernet  ·  DHCP"; selected: true
                   desc: "Automatic address, DNS and clock. The easy path." }
            Card { title: "Wi-Fi"
                   desc: "Pick a network; password goes straight to wpa_supplicant (0600), never into setup files." }
            Field { width: 830; label: "Package mirror"
                    value: "https://dl-cdn.alpinelinux.org/alpine/v3.22"
                    hint: "Alpine main + community. AirCake payloads come from the medium first." }
        } }
    Component { id: finishPage
        Column { spacing: 20
            Card { title: "GRUB  ·  EFI"; selected: root.bootloader === "grub-efi"
                   desc: "512 MB EFI partition, Ember entry first, 5 second timeout."
                   onClicked: root.bootloader = "grub-efi" }
            Card { title: "GRUB  ·  BIOS / legacy"; selected: root.bootloader === "grub-bios"
                   desc: "For older machines without UEFI."
                   onClicked: root.bootloader = "grub-bios" }
            Card { title: "No bootloader"
                   desc: "You boot it your way. The system partition is still installed."
                   onClicked: root.bootloader = "none" }
            Text { width: 830; wrapMode: Text.Wrap; color: "#ffb27a"
                   font.pixelSize: 18; lineHeight: 1.4
                   text: "Finish writes setup.conf (no passwords), unmounts, and reboots into the chosen desktop. Remove the installer medium when asked." }
        } }
    Component { id: preparePage
        Column { spacing: 22
            Card { title: "Internal disk  ·  238 GB"; selected: true
                   desc: "NVMe SSD — EmberKen, battery and network checks passed." }
            Row { spacing: 20
                Card { width: 405; title: "Guided: whole disk"
                       selected: root.partition === "guided-whole-disk"
                       desc: "512 MB EFI + one system partition. Recommended."
                       onClicked: root.partition = "guided-whole-disk" }
                Card { width: 405; title: "Manual partitioning"
                       selected: root.partition === "manual"
                       desc: "Recorded today; guided execution only until the partition editor lands."
                       onClicked: root.partition = "manual" } }
            Card { title: "USB stick  ·  31 GB"
                   desc: "This is the installer medium. It cannot be the target." }
            Rectangle { width: 830; height: 150; radius: 18
                        color: "#14364e"; border.color: "#ff6b5a"; border.width: 2
                Text { x: 30; y: 24; text: "⚠  This erases the selected disk"
                       color: "#ffb27a"; font.pixelSize: 24; font.bold: true }
                Text { x: 30; y: 68; width: 760; wrapMode: Text.Wrap
                       color: "#fff7ed"; font.pixelSize: 19; lineHeight: 1.4
                       text: "A 512 MB Ember boot partition + one FlairiumOS system partition will be created. Whole-disk today, and it says so plainly." } }
        } }
    Component { id: copyPage
        Column { spacing: 26
            Text { text: "Copying base system  ·  1.4 GB of 2.3 GB"
                   color: "#ffb27a"; font.pixelSize: 18 }
            Rectangle { width: 830; height: 26; radius: 13; color: "#14364e"
                Rectangle { width: 515; height: 26; radius: 13; color: "#f2762e" } }
            Text { color: "#fff7ed"; font.pixelSize: 22; lineHeight: 1.9
                   text: "✓  Partition + format\n✓  EmberKen kernel + boot\n●  Base system (cage + AirCake)\n●  Payloads on medium verified" }
            Text { width: 830; wrapMode: Text.Wrap; color: "#ffb27a"
                   font.pixelSize: 18; lineHeight: 1.4
                   text: "Large .airp payloads sit in payloads/ on the medium with a manifest (name, size, SHA-256, chunks) and install offline in later steps." }
        } }
    Component { id: userPage
        Column { spacing: 16
            Row { spacing: 20
                Card { width: 405; height: 92; title: "Local account"; selected: true
                       desc: "Works offline. The default today." }
                Card { width: 405; height: 92; title: "Autek account"
                       desc: "Sync + sign-in. Coming later, never required." } }
            Row { spacing: 20
                Field { id: username; label: "Username"; value: "alyshia"
                        hint: "lowercase letters, numbers, - and _" }
                Field { label: "Display name"; value: "Alyshia"
                        hint: "shown on the lock screen + menus" } }
            Row { spacing: 20
                Field { label: "Hostname"; value: "flarium"
                        hint: "this machine's name on the network" }
                Field { label: "Root password"; value: ""; echo: true
                        hint: "empty = locked root, doas via wheel" } }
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
        color: selected ? "#14364e" : "#14364e"
        border.color: selected ? "#a9ddf5" : "#2a5a7a"
        border.width: selected ? 3 : 2
        Text { x: 24; y: 18; text: parent.title; color: "#fff7ed"
               font.pixelSize: 24; font.bold: true }
        Text { x: 24; y: 56; width: parent.width - 60; wrapMode: Text.Wrap
               text: parent.desc; color: "#ffb27a"; font.pixelSize: 18 }
        MouseArea { anchors.fill: parent; onClicked: parent.clicked() }
    }
    component Field: Column {
        property string label; property string value
        property string hint; property bool echo: false
        width: 405; spacing: 8
        Text { text: label; color: "#fff7ed"; font.bold: true; font.pixelSize: 18 }
        Rectangle { width: 405; height: 56; radius: 12; color: "#0f2b3d"
                    border.color: "#2a5a7a"; border.width: 2
            TextInput { anchors.fill: parent; anchors.margins: 16
                        text: value; color: "#fff7ed"; font.pixelSize: 21
                        echoMode: echo ? TextInput.Password : TextInput.Normal } }
        Text { text: hint; color: "#ffb27a"; font.pixelSize: 15 }
    }

    Rectangle { // Back
        visible: root.step > 0
        x: 390; y: 706; width: 120; height: 54; radius: 14
        color: "#14364e"; border.color: "#2a5a7a"; border.width: 2
        Text { anchors.centerIn: parent; text: "← Back"; color: "#fff7ed"
               font.pixelSize: 20; font.bold: true }
        MouseArea { anchors.fill: parent; onClicked: { root.stepDir = -1; root.step-- } }
    }
    Rectangle { // Next / Finish
        x: 940; y: 706; width: 280; height: 54; radius: 14; color: "#f2762e"
        Text { anchors.centerIn: parent; color: "#0f2b3d"
               font.pixelSize: 21; font.bold: true
               text: ["Continue →", "Continue →", "Prepare disk →",
                      "Continue →", "Continue →", "Install desktop →",
                      "Continue →", "Finish & reboot →"][root.step] }
        MouseArea { anchors.fill: parent; onClicked: {
            if (root.step < 7) { root.stepDir = 1; root.step++ }
            else console.log("FLARIUM_INSTALL_CHOICES " + JSON.stringify(
                {language: root.language, keyboard: root.keyboard,
                 hostname: root.hostname, timezone: root.timezone,
                 mirror: root.mirror, partition: root.partition,
                 bootloader: root.bootloader,
                 desktop: root.desktop, runtimes: root.runtimes}))
        } }
    }
}
