// Flair Store 0.3.0 -- shopfront face: awning, hero shelf, cards.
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
    property string query: ""
    property string selected: ""
    property bool busy: false
    property bool statusOk: true
    property string statusText: ""
    property bool passwordOpen: false
    property string passwordText: ""
    property string pendingAction: ""
    property string pendingPackage: ""
    property string lastResult: ""
    property bool autotestDone: false

    // Test automation (boot proof only): when the Store was started with
    // FLARIUM_STORE_AUTOTEST=1, run the one action the harness asked for
    // through the same ask/runPending path a button click uses.
    Timer {
        interval: (root.appData && root.appData.autotestDelay) ? root.appData.autotestDelay : 1200
        repeat: false
        running: !!(root.appData && root.appData.autotest) && !root.autotestDone
        onTriggered: {
            root.autotestDone = true
            var port = root.appData.bridgePort
            var xhr = new XMLHttpRequest()
            xhr.open("GET", "http://127.0.0.1:" + port + "/autotest?token=" + root.appData.bridgeToken)
            xhr.onreadystatechange = function() {
                if (xhr.readyState !== XMLHttpRequest.DONE || xhr.status !== 200) return
                try {
                    var r = JSON.parse(xhr.responseText)
                    root.ask(r.action, r.package)
                    root.passwordText = r.password || ""
                    root.runPending()
                } catch (e) {
                    root.statusOk = false
                    root.statusText = "Autotest request failed"
                    root.logState(root.statusText)
                }
            }
            xhr.send()
        }
    }

    function label(action, pkg) {
        if (action === "update") return "fetching the package index"
        if (action === "install") return "installing " + pkg
        if (action === "remove") return "removing " + pkg
        return action
    }
    function logState(message) {
        console.log("FLARIUM_STORE_STATE " + JSON.stringify({
            busy: root.busy,
            ok: root.statusOk,
            message: message,
            indexAvailable: !!(root.appData && root.appData.indexAvailable),
            packages: (root.appData && root.appData.packages || []).length
        }))
    }
    function ask(action, pkg) {
        if (root.busy) return
        root.pendingAction = action
        root.pendingPackage = pkg || ""
        root.passwordText = ""
        root.passwordOpen = true
    }
    function runPending() {
        if (root.busy) return
        var action = root.pendingAction
        var pkg = root.pendingPackage
        var password = root.passwordText
        root.passwordOpen = false
        root.passwordText = ""
        root.busy = true
        root.statusOk = true
        root.statusText = "Working: " + root.label(action, pkg) + "..."
        root.selected = pkg
        root.logState(root.statusText)

        var port = root.appData.bridgePort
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
                        indexAvailable: !!r.indexAvailable,
                        packages: r.packages || [],
                        bridgePort: port,
                        bridgeToken: root.appData.bridgeToken,
                        autotest: false,
                        autotestDelay: root.appData.autotestDelay || 1200
                    }
                } catch (e) {
                    root.statusOk = false
                    root.statusText = "Action failed: bad reply from the Store backend"
                }
            } else {
                root.statusOk = false
                root.statusText = "Action failed: could not reach the Store backend (HTTP " + xhr.status + ")"
            }
            root.lastResult = root.statusText
            root.logState(root.statusText)
        }
        xhr.send(JSON.stringify({
            token: root.appData.bridgeToken,
            action: action,
            package: pkg,
            password: password
        }))
    }
    function visiblePackages() {
        var list = (root.appData && root.appData.packages) || []
        if (root.query === "") return list
        var q = root.query.toLowerCase()
        var out = []
        for (var i = 0; i < list.length; i++) {
            var p = list[i]
            if (p.name.toLowerCase().indexOf(q) >= 0 ||
                (p.description || "").toLowerCase().indexOf(q) >= 0) out.push(p)
        }
        return out
    }

    fullRepresentation: Rectangle {
        implicitWidth: 940
        implicitHeight: 640
        color: "#0f2b3d"

        // Awning stripes.
        Row {
            id: awning
            width: parent.width; height: 54
            Repeater {
                model: 16
                Rectangle { width: awning.width / 16; height: awning.height; color: index % 2 === 0 ? "#f2762e" : "#fff7ed" }
            }
        }
        Rectangle { anchors.fill: parent; anchors.margins: 1; color: "transparent"; border.color: "#2a5a7a"; border.width: 1 }

        ColumnLayout {
            anchors.fill: parent
            anchors.topMargin: 66
            anchors.leftMargin: 22
            anchors.rightMargin: 22
            anchors.bottomMargin: 18
            spacing: 12

            RowLayout {
                spacing: 12
                Text { text: "Flair Store"; color: "#ffb27a"; font.pixelSize: 28; font.bold: true }
                Item { Layout.fillWidth: true }
                Rectangle {
                    width: 280; height: 36; radius: 18; color: "#14364e"; border.color: "#a9ddf5"; border.width: 1
                    TextInput {
                        anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 12
                        verticalAlignment: Text.AlignVCenter
                        color: "#fff7ed"; font.pixelSize: 14
                        text: root.query
                        onTextChanged: if (activeFocus) root.query = text
                    }
                    Text { anchors.left: parent.left; anchors.leftMargin: 16; anchors.verticalCenter: parent.verticalCenter; text: "Search packages"; color: "#b9d2e0"; visible: root.query === "" }
                }
                Rectangle {
                    width: 130; height: 36; radius: 4
                    color: root.appData.indexAvailable ? "#1d4a66" : "#f2762e"
                    border.color: "#a9ddf5"
                    opacity: root.busy ? 0.5 : 1.0
                    Text { anchors.centerIn: parent; text: "FETCH INDEX"; color: root.appData.indexAvailable ? "#fff7ed" : "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; enabled: !root.busy; onClicked: root.ask("update", "") }
                }
            }

            Rectangle {
                Layout.fillWidth: true; height: 64; radius: 8; color: "#14364e"; border.color: "#2a5a7a"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 14; spacing: 16
                    Rectangle { width: 38; height: 38; radius: 19; color: "#f2762e"; Text { anchors.centerIn: parent; text: "F"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 18 } }
                    ColumnLayout {
                        spacing: 2
                        Text { text: "Hero shelf"; color: "#fff7ed"; font.pixelSize: 16; font.bold: true }
                        Text { text: root.appData.indexAvailable ? "Packages from AirCake's signed indexes. Install and remove straight through AirCake." : "No cached index yet. Press Fetch Index to run aircake update."; color: "#b9d2e0"; font.pixelSize: 12 }
                    }
                }
            }

            // Running state, result and error text stay inside the window.
            Rectangle {
                Layout.fillWidth: true
                height: root.statusText !== "" ? 46 : 0
                visible: root.statusText !== ""
                radius: 6
                color: root.busy ? "#14364e" : (root.statusOk ? "#173f2f" : "#5a1f1f")
                border.color: root.busy ? "#a9ddf5" : (root.statusOk ? "#7fd6a0" : "#ff8a7a")
                border.width: 1
                Text {
                    anchors.fill: parent
                    anchors.margins: 10
                    verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.Wrap
                    elide: Text.ElideRight
                    maximumLineCount: 2
                    text: root.busy ? ("Working: " + root.statusText.replace(/^Working: /, "")) : root.statusText
                    color: root.busy ? "#a9ddf5" : (root.statusOk ? "#d8ffe6" : "#ffd6cf")
                    font.pixelSize: 12
                }
            }

            ListView {
                id: grid
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 10
                model: root.visiblePackages()
                delegate: Rectangle {
                    width: grid.width
                    height: 72
                    radius: 8
                    color: root.selected === modelData.name ? "#1d4a66" : "#14364e"
                    border.color: modelData.installed ? "#a9ddf5" : "#2a5a7a"
                    border.width: 1
                    RowLayout {
                        anchors.fill: parent; anchors.margins: 12; spacing: 14
                        Rectangle {
                            width: 44; height: 44; radius: 8; color: "#1d4a66"; border.color: "#ffb27a"
                            Text { anchors.centerIn: parent; text: (modelData.name || "?").charAt(0).toUpperCase(); color: "#ffb27a"; font.pixelSize: 20; font.bold: true }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 2
                            Text { text: modelData.name + "  " + (modelData.version || ""); color: "#fff7ed"; font.pixelSize: 15; font.bold: true }
                            Text { text: modelData.description || ""; color: "#b9d2e0"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                        }
                        Rectangle {
                            width: 94; height: 32; radius: 4
                            color: modelData.installed ? "#1d4a66" : "#f2762e"
                            border.color: modelData.installed ? "#a9ddf5" : "#f2762e"
                            opacity: root.busy ? 0.5 : 1.0
                            Text { anchors.centerIn: parent; text: modelData.installed ? "INSTALLED" : "INSTALL"; color: modelData.installed ? "#fff7ed" : "#0f2b3d"; font.bold: true; font.pixelSize: 11 }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !root.busy
                                onClicked: {
                                    root.selected = modelData.name
                                    root.ask(modelData.installed ? "remove" : "install", modelData.name)
                                }
                            }
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: ((root.appData && root.appData.packages || []).length) + " packages known"
            }
        }

        // Password prompt: the Store asks here, doas checks the answer.
        Rectangle {
            visible: root.passwordOpen
            anchors.fill: parent
            color: "#b00f2b3d"
            Rectangle {
                width: 460; height: 210; radius: 10
                anchors.centerIn: parent
                color: "#14364e"; border.color: "#ffb27a"; border.width: 2
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 12
                    Text {
                        text: "Password needed"
                        color: "#ffb27a"; font.pixelSize: 18; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: "Flair Store will ask doas to " + root.label(root.pendingAction, root.pendingPackage) + ". Enter your own password."
                        color: "#fff7ed"; font.pixelSize: 12
                    }
                    Rectangle {
                        Layout.fillWidth: true; height: 36; radius: 6
                        color: "#0f2b3d"; border.color: "#a9ddf5"; border.width: 1
                        TextInput {
                            id: passwordInput
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            verticalAlignment: Text.AlignVCenter
                            color: "#fff7ed"; font.pixelSize: 14
                            echoMode: TextInput.Password
                            focus: root.passwordOpen
                            text: root.passwordText
                            onTextChanged: if (activeFocus) root.passwordText = text
                            onAccepted: root.runPending()
                        }
                    }
                    RowLayout {
                        spacing: 12
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 100; height: 34; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "CANCEL"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: {
                                    root.passwordOpen = false
                                    root.passwordText = ""
                                    root.statusOk = true
                                    root.statusText = "Cancelled."
                                    root.logState(root.statusText)
                                }
                            }
                        }
                        Rectangle {
                            width: 100; height: 34; radius: 4; color: "#f2762e"
                            Text { anchors.centerIn: parent; text: "OK"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: root.runPending()
                            }
                        }
                    }
                }
            }
        }
    }
}
