// Flair Settings 0.2.0 -- sidebar categories face.
// Actions go to the Rust bridge over 127.0.0.1; the window stays open while
// the action runs and shows the running state, result or error text.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root
    preferredRepresentation: fullRepresentation
    implicitWidth: 940
    implicitHeight: 640
    // plasmawindowed takes the window minimum size from the Layout
    // attached properties; without these the window opens at the tiny
    // 160x160 fallback and clips the app UI.
    Layout.minimumWidth: 940
    Layout.minimumHeight: 640

    property var appData: @FLARIUM_DATA@
    property string page: "appearance"
    property bool busy: false
    property bool statusOk: true
    property string statusText: ""
    property string lastAction: ""
    property string lastValue: ""
    property string autotestStage: ""
    property bool autotestDone: false

    function label(action, value) {
        if (action === "appearance") return "setting colour scheme to " + value
        if (action === "night") return "turning night colour " + value
        if (action === "text-size") return "changing text size to " + value + "%"
        if (action === "cursor-size") return "changing cursor size to " + value + "px"
        if (action === "clock") return "changing clock to " + value + "-hour"
        if (action === "charge-limit") return "setting charge limit to " + value + "%"
        if (action === "battery-saver") return "turning battery saver " + value
        if (action === "motion") return "setting motion to " + value
        if (action === "nudges") return "setting update nudges " + value
        if (action === "quiet-hours") return value === "off" ? "turning quiet hours off" : "setting quiet hours to " + value
        if (action === "updates") return "checking for updates"
        if (action === "wallpaper") return "applying the Flarium wallpaper"
        if (action === "usb-power") return "reading USB power (read-only)"
        if (action === "ports") return "reading maker ports (read-only, opening nothing)"
        if (action === "refresh") return "refreshing values"
        if (action === "about") return "reading build information"
        return action
    }
    function logState(message) {
        console.log("FLARIUM_SETTINGS_STATE " + JSON.stringify({
            busy: root.busy,
            ok: root.statusOk,
            action: root.lastAction,
            value: root.lastValue,
            message: message,
            appearance: root.appData.appearance,
            night: root.appData.night
        }))
    }

    // Boot proof automation only: when Settings is started with
    // FLARIUM_SETTINGS_AUTOTEST=1 this runs the same runAction() path a
    // button click uses.
    Timer {
        id: firstTimer
        interval: (root.appData && root.appData.autotestDelay) ? root.appData.autotestDelay : 1200
        repeat: false
        running: !!(root.appData && root.appData.autotest) && !root.autotestDone
        onTriggered: {
            root.autotestDone = true
            root.autotestStage = "first"
            var a = root.appData.autotestAction
            var v = root.appData.autotestValue || ""
            if (a === "night") root.page = "night"
            else if (a === "appearance") root.page = "appearance"
            else if (a === "charge-limit" || a === "quiet-hours") root.page = "battery"
            else if (a === "usb-power") root.page = "usb"
            else if (a === "ports") root.page = "ports"
            else if (a === "text-size" || a === "cursor-size") root.page = "accessibility"
            root.runAction(a, v)
        }
    }
    Timer {
        id: secondTimer
        interval: (root.appData && root.appData.autotestStepDelay) ? root.appData.autotestStepDelay : 5000
        repeat: false
        onTriggered: {
            root.autotestStage = "second"
            var a2 = root.appData.autotestAction2 || ""
            var v2 = root.appData.autotestValue2 || ""
            if (a2 === "night") root.page = "night"
            else if (a2 === "appearance") root.page = "appearance"
            else if (a2 === "charge-limit" || a2 === "quiet-hours") root.page = "battery"
            else if (a2 === "usb-power") root.page = "usb"
            else if (a2 === "ports") root.page = "ports"
            else if (a2 === "text-size" || a2 === "cursor-size") root.page = "accessibility"
            root.runAction(a2, v2)
        }
    }

    function runAction(action, value) {
        if (root.busy) return
        if (!root.appData || !root.appData.bridgePort) {
            root.statusOk = false
            root.statusText = "Settings backend is not available."
            root.logState(root.statusText)
            return
        }
        root.lastAction = action
        root.lastValue = value || ""
        root.busy = true
        root.statusOk = true
        root.statusText = "Working: " + root.label(action, value) + "..."
        root.logState(root.statusText)

        var port = root.appData.bridgePort
        var old = root.appData
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/action")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.busy = false
            if (xhr.status === 200) {
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.statusOk = !!r.ok
                    root.statusText = r.message || (r.ok ? "Done." : "Action failed.")
                    root.appData = {
                        appearance: r.appearance || old.appearance,
                        night: r.night || old.night,
                        textSize: r.textSize || old.textSize,
                        cursorSize: r.cursorSize || old.cursorSize,
                        clock: r.clock || old.clock,
                        batterySaver: r.batterySaver || old.batterySaver,
                        motion: r.motion || old.motion,
                        nudges: r.nudges || old.nudges,
                        quietHours: r.quietHours || old.quietHours,
                        chargeLimit: r.chargeLimit || old.chargeLimit,
                        usbPower: r.usbPower || old.usbPower,
                        makerPorts: r.makerPorts || old.makerPorts,
                        profile: r.profile || old.profile,
                        about: r.about || old.about,
                        wallpaper: r.wallpaper || old.wallpaper,
                        bridgePort: port,
                        bridgeToken: old.bridgeToken,
                        autotest: false,
                        autotestAction: old.autotestAction,
                        autotestValue: old.autotestValue,
                        autotestAction2: old.autotestAction2,
                        autotestValue2: old.autotestValue2,
                        autotestDelay: old.autotestDelay,
                        autotestStepDelay: old.autotestStepDelay
                    }
                } catch (e) {
                    root.statusOk = false
                    root.statusText = "Action failed: bad reply from the Settings backend"
                }
            } else {
                root.statusOk = false
                root.statusText = "Action failed: could not reach the Settings backend (HTTP " + xhr.status + ")"
            }
            root.logState(root.statusText)
            if (root.autotestStage === "first" && old.autotestAction2) {
                secondTimer.restart()
            }
        }
        xhr.send(JSON.stringify({
            token: old.bridgeToken,
            action: action,
            value: value || ""
        }))
    }

    fullRepresentation: Rectangle {
        implicitWidth: 940
        implicitHeight: 640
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
                            { id: "battery", label: "Battery" },
                            { id: "usb", label: "USB Power" },
                            { id: "ports", label: "Maker Ports" },
                            { id: "accessibility", label: "Accessibility" },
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
                                    if (modelData.id === "updates") root.runAction("updates", "")
                                    else if (modelData.id === "wallpaper") root.runAction("wallpaper", "")
                                    else if (modelData.id === "system") root.runAction("system-settings", "")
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
                        MouseArea { anchors.fill: parent; onClicked: root.runAction("mode", "") }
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
                            : root.page === "battery" ? "Battery"
                            : root.page === "usb" ? "USB Power"
                            : root.page === "ports" ? "Maker Ports"
                            : root.page === "accessibility" ? "Accessibility"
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
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("appearance", "ember") }
                            }
                            Rectangle {
                                width: 170; height: 46; radius: 6
                                color: root.appData.appearance === "breeze" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "BREEZE DARK"; color: root.appData.appearance === "breeze" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("appearance", "breeze") }
                            }
                        }
                        Text { text: "Changes the Plasma colour scheme and saves ~/.config/flarium/settings.conf. A failed change is shown as an error and saves nothing."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    }

                    // Night Light page.
                    ColumnLayout {
                        visible: root.page === "night"
                        spacing: 12
                        Text { text: "KWin Night Color: " + root.appData.night; color: "#fff7ed"; font.pixelSize: 15 }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 130; height: 44; radius: 6
                                color: root.appData.night === "on" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "NIGHT ON"; color: root.appData.night === "on" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("night", "on") }
                            }
                            Rectangle {
                                width: 130; height: 44; radius: 6
                                color: root.appData.night === "off" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "NIGHT OFF"; color: root.appData.night === "off" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("night", "off") }
                            }
                        }
                        Text { text: "Writes KWin's NightColor setting in ~/.config/kwinrc and checks KWin really has it running."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    }

                    // Battery page: charge limit, battery saver, motion and nudges.
                    ColumnLayout {
                        visible: root.page === "battery"
                        spacing: 8
                        Text {
                            text: root.appData.chargeLimit === "unknown"
                                ? "Charge limit: unknown (saved value is not 80 or 100)"
                                : "Charge limit: " + root.appData.chargeLimit + "%"
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 170; height: 42; radius: 6
                                color: root.appData.chargeLimit === "80" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "80% LONGEVITY"; color: root.appData.chargeLimit === "80" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("charge-limit", "80") }
                            }
                            Rectangle {
                                width: 170; height: 42; radius: 6
                                color: root.appData.chargeLimit === "100" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "100% FULL"; color: root.appData.chargeLimit === "100" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("charge-limit", "100") }
                            }
                        }
                        Text { text: "80% is kinder to the battery for mostly-plugged-in days. It only counts as applied when the battery exposes a charge threshold; on hardware without one the choice is saved and the result says so plainly, never a fake success. Some firmware resets the threshold on reboot."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }

                        Text {
                            text: "Battery saver: " + root.appData.batterySaver
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.batterySaver === "on" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "SAVER ON"; color: root.appData.batterySaver === "on" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("battery-saver", "on") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.batterySaver === "off" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "SAVER OFF"; color: root.appData.batterySaver === "off" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("battery-saver", "off") }
                            }
                        }
                        Text { text: "Battery saver records reduced motion and quiet update nudges, and remembers your own choices to put back when turned off. It does not touch night colour."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }

                        Text {
                            text: "Motion: " + root.appData.motion
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.motion === "full" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "FULL"; color: root.appData.motion === "full" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("motion", "full") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.motion === "reduced" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "REDUCED"; color: root.appData.motion === "reduced" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("motion", "reduced") }
                            }
                        }
                        Text {
                            text: "Update nudges: " + root.appData.nudges
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.nudges === "on" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "ON"; color: root.appData.nudges === "on" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("nudges", "on") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.nudges === "quiet" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "QUIET"; color: root.appData.nudges === "quiet" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("nudges", "quiet") }
                            }
                        }
                        Text { text: "Honest limit: motion is recorded only; the shell does not read it yet. Update nudges are read by the update watcher: quiet shows no nudge."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Text {
                            text: root.appData.quietHours === "unknown"
                                ? "Quiet hours: unknown (saved value is not off or HH:MM-HH:MM)"
                                : "Quiet hours: " + root.appData.quietHours
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 110; height: 42; radius: 6
                                color: root.appData.quietHours === "off" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "OFF"; color: root.appData.quietHours === "off" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("quiet-hours", "off") }
                            }
                            Rectangle {
                                width: 170; height: 42; radius: 6
                                color: root.appData.quietHours === "22:00-07:00" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "22:00-07:00"; color: root.appData.quietHours === "22:00-07:00" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("quiet-hours", "22:00-07:00") }
                            }
                            Rectangle {
                                width: 170; height: 42; radius: 6
                                color: root.appData.quietHours === "23:00-08:00" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "23:00-08:00"; color: root.appData.quietHours === "23:00-08:00" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("quiet-hours", "23:00-08:00") }
                            }
                        }
                        Text { text: "Inside quiet hours the update watcher delays its nudge until the window ends; it never drops it forever. Presets only here; a custom window is flarium-settings quiet-hours HH:MM-HH:MM."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    }

                    // USB Power page: read-only may-sleep vs always-on rows,
                    // the same words `flarium-settings usb-power` prints.
                    ColumnLayout {
                        visible: root.page === "usb"
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: root.appData.usbPower
                            color: "#fff7ed"; font.pixelSize: 13; font.family: "monospace"
                            wrapMode: Text.WordWrap
                        }
                        Text { text: "Read-only: this page changes nothing. May sleep means the kernel is allowed to sleep the device when idle; it wakes on use. Always on is the safe choice for keyboards and storage you are using. Unknown means the kernel exposes no power control, never a guess."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Rectangle {
                            width: 170; height: 42; radius: 6
                            color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "REFRESH"; color: "#fff7ed"; font.bold: true }
                            MouseArea { anchors.fill: parent; onClicked: root.runAction("usb-power", "") }
                        }
                    }

                    // Maker Ports page: read-only ttyACM/ttyUSB rows,
                    // the same words `flarium-settings ports` prints.
                    // Nothing is opened -- opening can reset a board.
                    ColumnLayout {
                        visible: root.page === "ports"
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: root.appData.makerPorts
                            color: "#fff7ed"; font.pixelSize: 13; font.family: "monospace"
                            wrapMode: Text.WordWrap
                        }
                        Text { text: "Read-only: this page opens nothing, because opening a port can reset a board. Access above is the permission bits, not a promise your user is in the right group. Plug a board in, then refresh."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Rectangle {
                            width: 170; height: 42; radius: 6
                            color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "REFRESH"; color: "#fff7ed"; font.bold: true }
                            MouseArea { anchors.fill: parent; onClicked: root.runAction("ports", "") }
                        }
                    }

                    // Accessibility page: text size, cursor size and motion.
                    ColumnLayout {
                        visible: root.page === "accessibility"
                        spacing: 8
                        Text {
                            text: root.appData.textSize === "unknown"
                                ? "Text size: unknown (saved value is not 100, 125 or 150)"
                                : "Text size: " + root.appData.textSize + "%"
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.textSize === "100" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "100%"; color: root.appData.textSize === "100" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("text-size", "100") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.textSize === "125" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "125%"; color: root.appData.textSize === "125" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("text-size", "125") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.textSize === "150" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "150%"; color: root.appData.textSize === "150" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("text-size", "150") }
                            }
                        }
                        Text { text: "Scales the Plasma font sizes in kdeglobals and reads them back; 100% puts the original sizes back. A running Plasma session may keep the old fonts until it restarts."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Text {
                            text: root.appData.cursorSize === "unknown"
                                ? "Cursor size: unknown (saved value is not 24, 32 or 48)"
                                : "Cursor size: " + root.appData.cursorSize + "px"
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.cursorSize === "24" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "24PX"; color: root.appData.cursorSize === "24" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("cursor-size", "24") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.cursorSize === "32" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "32PX"; color: root.appData.cursorSize === "32" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("cursor-size", "32") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.cursorSize === "48" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "48PX"; color: root.appData.cursorSize === "48" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("cursor-size", "48") }
                            }
                        }
                        Text { text: "Writes cursorSize in kcminputrc and reads it back, for little screens and TV distance. A running Plasma session may keep the old pointer until it restarts."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Text {
                            text: "Motion: " + root.appData.motion
                            color: "#fff7ed"; font.pixelSize: 15
                        }
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.motion === "full" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "FULL"; color: root.appData.motion === "full" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("motion", "full") }
                            }
                            Rectangle {
                                width: 140; height: 42; radius: 6
                                color: root.appData.motion === "reduced" ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"
                                Text { anchors.centerIn: parent; text: "REDUCED"; color: root.appData.motion === "reduced" ? "#0f2b3d" : "#fff7ed"; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: root.runAction("motion", "reduced") }
                            }
                        }
                        Text { text: "Same motion setting as the Battery page. Honest limit: motion is recorded only for now; the shell does not read it yet, so reduced motion does not calm animations yet."; color: "#b9d2e0"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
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

                    // Running state, result or error text stay inside the window.
                    Rectangle {
                        Layout.fillWidth: true
                        height: root.statusText !== "" ? 46 : 0
                        visible: root.statusText !== ""
                        radius: 5
                        color: root.busy ? "#14364e" : (root.statusOk ? "#173f2f" : "#5a1f1f")
                        border.color: root.busy ? "#a9ddf5" : (root.statusOk ? "#7fd6a0" : "#ff8a7a")
                        Text {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            text: root.statusText
                            color: root.busy ? "#a9ddf5" : (root.statusOk ? "#d8ffe6" : "#ffd6cf")
                            font.pixelSize: 12
                        }
                    }

                    Text {
                        text: "Flair Settings 0.2.0 -- other pages remain in KDE System Settings during the transition."
                        color: "#b9d2e0"; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }
                }
            }
        }
    }
}
