// flarium-installer.qml -- cage installer wizard (docs/installer.md).
// Solid Ember, sidebar steps, one window and nothing behind it.
// The launcher substitutes @FLARIUM_DATA@ with real detected disks and the
// .aird driver catalogue (match state from /sys), then captures the choices
// line printed on Finish (FLARIUM_INSTALL_CHOICES) and runs flarium-install.
// Run: cage -- flarium-installer --window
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
    // Real data from the launcher: disks, driver catalogue + match state.
    property var bootData: @FLARIUM_DATA@
    Component.onCompleted: {
        stampAnim.start()
        if (!root.disk && bootData.disk) root.disk = bootData.disk
        root.initDrivers()
        keyCatcher.forceActiveFocus()
    }
    SpringAnimation { id: stampAnim; target: root; property: "stampScale"
        to: 1.0; spring: 4.2; damping: 0.38; epsilon: 0.0005 }
    property int step: 0
    property int stepDir: 1
    onStepChanged: { contentSlide.restart() }
    property string disk: ""
    property string desktop: "light"
    property var runtimes: ({android: true, windows: false, macos: false})
    property string language: bootData.user ? bootData.user.language : "en_US.UTF-8"
    property string keyboard: bootData.user ? bootData.user.keyboard : "us"
    property string hostname: bootData.user ? bootData.user.hostname : "flarium"
    property string username: bootData.user ? bootData.user.username : "flarium"
    property string displayName: bootData.user ? bootData.user.display_name : "Flarium"
    property string password: ""
    property string rootPassword: ""
    property string timezone: bootData.user ? bootData.user.timezone : "America/Chicago"
    property string mirror: bootData.user ? bootData.user.mirror : "github:OpenFiddles/Flairium-KDE@main"
    property string partition: "guided-whole-disk"
    property string bootloader: "grub-efi"
    property var driverSel: ({})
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
        {label: "Drivers", desc: "AirDrivers (.aird)",
         title: "Drivers",
         sub: "Matched to this system's real /sys hardware. Matched drivers are preselected."},
        {label: "Make it yours", desc: "hostname · root · user",
         title: "Make it yours",
         sub: "Sign in later with Autek, or just make a local user now."},
        {label: "Desktop & software", desc: "Mobile · Light · Full · apps",
         title: "Choose your desktop",
         sub: "Installed onto the disk now — from the medium if bundled, else downloaded."},
        {label: "Runtimes", desc: "Android · Windows · macOS",
         title: "Runtimes",
         sub: "Which app worlds should this machine speak?"},
        {label: "Finish", desc: "install · setup.conf",
         title: "Install & finish",
         sub: "flarium-install writes setup.conf, installs selected drivers, and keeps the medium safe."}]

    function toggleDriver(name) {
        var next = {}
        for (var k in root.driverSel) next[k] = root.driverSel[k]
        next[name] = !root.driverSel[name]
        root.driverSel = next
    }
    function initDrivers() {
        var s = {}
        var rows = root.bootData.drivers || []
        for (var i = 0; i < rows.length; i++)
            s[rows[i].name] = rows[i].recommended === true
        root.driverSel = s
    }
    function selectedDrivers() {
        var out = []
        var rows = root.bootData.drivers || []
        for (var i = 0; i < rows.length; i++) {
            if (root.driverSel[rows[i].name] === true) out.push(rows[i].name)
        }
        return out
    }
    function next() {
        if (root.step < root.steps.length - 1) { root.stepDir = 1; root.step++ }
        else root.finish()
    }
    function back() { if (root.step > 0) { root.stepDir = -1; root.step-- } }
    function finish() {
        console.log("FLARIUM_INSTALL_CHOICES " + JSON.stringify(
            {disk: root.disk,
             language: root.language, keyboard: root.keyboard,
             hostname: root.hostname, timezone: root.timezone,
             mirror: root.mirror, partition: root.partition,
             bootloader: root.bootloader, username: root.username,
             display_name: root.displayName, password: root.password,
             root_password: root.rootPassword,
             drivers_selected: root.selectedDrivers(),
             desktop: root.desktop, runtimes: root.runtimes}))
        quitTimer.start()
    }
    Timer { id: quitTimer; interval: 150; onTriggered: Qt.quit() }

    Rectangle { // sidebar
        width: 330; height: parent.height; color: "#0f2b3d"
        Rectangle { x: 330; width: 4; height: parent.height; color: "#f2762e" }
        Text { x: 34; y: 30; text: "FlairiumOS"; color: "#fff7ed"
               font.pixelSize: 32; font.italic: true }
        Text { x: 36; y: 72; text: "Ember installer"; color: "#ffb27a"
               font.pixelSize: 16 }
        // Flarium Motion preset 8: indicator springs between steps
        // (spring 3.2 / damping 0.34, FlariumMotionPresets.qml).
        Rectangle {
            x: 22; width: 6; height: 54; radius: 3; color: "#f2762e"; z: 2
            y: 108 + root.step * 58
            Behavior on y { SpringAnimation { spring: 3.2; damping: 0.34; epsilon: 0.001 } }
        }
        Column {
            x: 22; y: 108; spacing: 4
            Repeater {
                model: root.steps
                Rectangle {
                    width: 286; height: 54; radius: 14
                    color: index === root.step ? "#14364e" : "transparent"
                    border.color: index === root.step ? "#a9ddf5" : "transparent"
                    border.width: 2
                    Rectangle {
                        x: 14; y: 11; width: 32; height: 32; radius: 16
                        color: index < root.step ? "#7ed38c"
                             : index === root.step ? "#f2762e" : "#2a5a7a"
                        Text { anchors.centerIn: parent
                               text: index < root.step ? "✓" : (index + 1)
                               color: "#0f2b3d"; font.bold: true; font.pixelSize: 16 }
                    }
                    Text { x: 60; y: 6; text: modelData.label
                           color: "#fff7ed"; font.pixelSize: 18
                           font.bold: index === root.step }
                    Text { x: 60; y: 27; text: modelData.desc
                           color: "#ffb27a"; font.pixelSize: 13 }
                }
            }
        }
        Text { x: 34; y: parent.height - 66
               text: "Single window · cage\nNo desktop behind this."
               color: "#ffb27a"; font.pixelSize: 14; lineHeight: 1.4 }
    }

    Text { x: 390; y: 44; text: root.steps[root.step].title
           color: "#fff7ed"; font.pixelSize: 42; font.bold: true }
    Text { x: 392; y: 102; width: 830; wrapMode: Text.Wrap; text: root.steps[root.step].sub
           color: "#ffb27a"; font.pixelSize: 20 }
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
                              driversPage, userPage, desktopPage, runtimesPage,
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
            Field { width: 830; label: "Package index (AirCake)"
                    value: "github:OpenFiddles/Flairium-KDE@main"
                    hint: "Signed AirCake index: github:, bitbucket:, gitlab: or an http(s) URL. Payloads come from the medium first." }
        } }
    Component { id: preparePage
        Column { spacing: 16
            Repeater {
                model: root.bootData.disks || []
                Card { width: 830; height: 84
                       title: modelData.device + "  ·  " + modelData.size_gib.toFixed(1) + " GiB"
                       selected: root.disk === modelData.device
                       desc: modelData.model + (root.disk === modelData.device ? " — selected target" : " — click to select")
                       onClicked: root.disk = modelData.device }
            }
            Text { visible: !(root.bootData.disks && root.bootData.disks.length)
                   text: "No writable target disk found. Attach a disk of at least 4 GiB."
                   color: "#ff6b5a"; font.pixelSize: 20 }
            Row { spacing: 20
                Card { width: 405; height: 92; title: "Guided: whole disk"
                       selected: root.partition === "guided-whole-disk"
                       desc: "512 MB EFI + one system partition. Recommended."
                       onClicked: root.partition = "guided-whole-disk" }
                Card { width: 405; height: 92; title: "Manual partitioning"
                       selected: root.partition === "manual"
                       desc: "Recorded today; guided execution only."
                       onClicked: root.partition = "manual" } }
            Rectangle { width: 830; height: 124; radius: 18
                        color: "#14364e"; border.color: "#ff6b5a"; border.width: 2
                Text { x: 30; y: 18; text: "⚠  This erases the selected disk"
                       color: "#ffb27a"; font.pixelSize: 24; font.bold: true }
                Text { x: 30; y: 58; width: 760; wrapMode: Text.Wrap
                       color: "#fff7ed"; font.pixelSize: 18; lineHeight: 1.3
                       text: "Target: " + (root.disk || "none selected") + ". A 512 MB EFI partition + one FlairiumOS ext4 system partition will be created." } }
        } }
    Component { id: copyPage
        Column { spacing: 26
            Text { text: "Base system copy runs on Finish — verified step by step"
                   color: "#ffb27a"; font.pixelSize: 18 }
            Rectangle { width: 830; height: 26; radius: 13; color: "#14364e"
                Rectangle { width: 515; height: 26; radius: 13; color: "#f2762e" } }
            Text { color: "#fff7ed"; font.pixelSize: 22; lineHeight: 1.9
                   text: "✓  Partition + format (GPT + FAT32 ESP + ext4 root)\n✓  EmberKen kernel + boot\n●  Base system (cage + AirCake + Flarium tools)\n●  .aird drivers installed with SHA-256 check" }
            Text { width: 830; wrapMode: Text.Wrap; color: "#ffb27a"
                   font.pixelSize: 18; lineHeight: 1.4
                   text: "Large .airp payloads sit in payloads/ on the medium with a manifest (name, size, SHA-256, chunks) and install offline in later steps." }
        } }
    Component { id: driversPage
        Column { spacing: 12
            Repeater {
                model: root.bootData.drivers || []
                Card { width: 830; height: 98
                       title: modelData.name + "  " + modelData.version + "  ·  " +
                              (root.driverSel[modelData.name] ? "SELECTED" : "not selected")
                       selected: root.driverSel[modelData.name] === true
                       desc: modelData.category + "  ·  " +
                             (modelData.matched
                              ? "MATCH " + modelData.matched_devices.join(", ")
                              : "NO MATCH") + "  ·  " + modelData.description
                       onClicked: root.toggleDriver(modelData.name) }
            }
            Text { width: 830; wrapMode: Text.Wrap; color: "#ffb27a"
                   font.pixelSize: 16
                   text: "Catalogue: " + (root.bootData.drivers_dir || "/usr/share/flarium/drivers") +
                         "  ·  detected from real /sys. Click a card or press 1-4 to toggle; selected .aird payloads install hash-verified into the target root." }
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
                   text: "Finish runs flarium-install: writes setup.conf (no passwords), installs the selected .aird drivers + drivers.json, and records the payload queue." }
        } }
    Component { id: userPage
        Column { spacing: 14
            Row { spacing: 20
                Card { width: 405; height: 82; title: "Local account"; selected: true
                       desc: "Works offline. The default today." }
                Card { width: 405; height: 82; title: "Autek account"
                       desc: "Sync + sign-in. Coming later, never required." } }
            Row { spacing: 20
                Field { label: "Username"; value: root.username
                        hint: "lowercase letters, numbers, - and _"
                        onEdited: root.username = text }
                Field { label: "Display name"; value: root.displayName
                        hint: "shown on the lock screen + menus"
                        onEdited: root.displayName = text } }
            Row { spacing: 20
                Field { label: "Hostname"; value: root.hostname
                        hint: "this machine's name on the network"
                        onEdited: root.hostname = text }
                Field { label: "Root password"; value: ""; echo: true
                        hint: "empty = locked root, doas via wheel"
                        onEdited: root.rootPassword = text } }
            Row { spacing: 20
                Field { label: "Password"; value: ""; echo: true
                        hint: "empty = no password"
                        onEdited: root.password = text }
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
        Text { x: 24; y: 14; text: parent.title; color: "#fff7ed"
               font.pixelSize: 21; font.bold: true }
        Text { x: 24; y: 48; width: parent.width - 60; wrapMode: Text.Wrap
               text: parent.desc; color: "#ffb27a"; font.pixelSize: 16 }
        MouseArea { anchors.fill: parent; onClicked: parent.clicked() }
    }
    component Field: Column {
        id: field
        property string label; property string value
        property string hint; property bool echo: false
        signal edited(string text)
        width: 405; spacing: 6
        Text { text: field.label; color: "#fff7ed"; font.bold: true; font.pixelSize: 17 }
        Rectangle { width: 405; height: 50; radius: 12; color: "#0f2b3d"
                    border.color: "#2a5a7a"; border.width: 2
            TextInput { id: input; anchors.fill: parent; anchors.margins: 14
                        text: field.value; color: "#fff7ed"; font.pixelSize: 20
                        echoMode: field.echo ? TextInput.Password : TextInput.Normal
                        onTextEdited: field.edited(text) } }
        Text { text: field.hint; color: "#ffb27a"; font.pixelSize: 14 }
    }

    Rectangle { // Back
        visible: root.step > 0
        x: 390; y: 706; width: 120; height: 54; radius: 14
        color: "#14364e"; border.color: "#2a5a7a"; border.width: 2
        Text { anchors.centerIn: parent; text: "← Back"; color: "#fff7ed"
               font.pixelSize: 20; font.bold: true }
        MouseArea { anchors.fill: parent; onClicked: root.back() }
    }
    Rectangle { // Next / Finish
        x: 940; y: 706; width: 280; height: 54; radius: 14; color: "#f2762e"
        Text { anchors.centerIn: parent; color: "#0f2b3d"
               font.pixelSize: 21; font.bold: true
               text: ["Continue →", "Continue →", "Prepare disk →",
                      "Continue →", "Continue →", "Continue →",
                      "Install desktop →", "Continue →", "Finish & install →"][root.step] }
        MouseArea { anchors.fill: parent; onClicked: root.next() }
    }
    Item { // keyboard: Right/Enter next, Left back, 1-4 toggle drivers
        id: keyCatcher
        anchors.fill: parent
        focus: true
        z: 100
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Right || event.key === Qt.Key_Return ||
                event.key === Qt.Key_Enter) {
                root.next(); event.accepted = true
            } else if (event.key === Qt.Key_Left) {
                root.back(); event.accepted = true
            } else if (root.step === 4 && "1234".indexOf(event.text) >= 0) {
                var rows = root.bootData.drivers || []
                var idx = parseInt(event.text) - 1
                if (idx < rows.length) root.toggleDriver(rows[idx].name)
                event.accepted = true
            }
        }
    }
}
