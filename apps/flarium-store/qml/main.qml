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
    property string page: "packages"
    property var historyData: ({receipts: [], chainOk: false, chainMessage: "Checking receipt chain...", chainProblems: [], error: null})
    property var details: ({})
    property string detailsPackage: ""
    property bool detailsLoading: false
    property string detailsError: ""
    property bool planOpen: false
    property bool planLoading: false
    property var planData: null
    property string planPackage: ""
    property string planError: ""
    property var wishlistData: ({ok: true, packages: [], error: null})
    property bool wishlistBusy: false
    property string wishlistMessage: ""
    property var spaceData: ({ok: true, error: null, totalRecordedBytes: null, ranked: [], unrecorded: [], rankedCount: 0, freeSpace: null, freeSpaceError: null})
    property int spaceTop: 10
    property bool spaceLoading: false
    property string spaceError: ""
    property var freshnessData: ({state: "unknown", freshness: "unknown", checkedAtEpoch: null, ageSeconds: null, packageCount: null, upToDate: null, headline: "Update check unknown", detail: "The Store backend has not reported the cached index yet."})

    Shortcut {
        sequence: "Esc"
        enabled: root.planOpen || root.page === "detail" || root.passwordOpen
        onActivated: {
            if (root.planOpen) root.closePlan()
            else if (root.page === "detail") root.backToList()
            else if (root.passwordOpen) {
                root.passwordOpen = false
                root.passwordText = ""
                root.statusOk = true
                root.statusText = "Cancelled."
                root.logState(root.statusText)
            }
        }
    }

    Component.onCompleted: {
        if (root.appData && root.appData.history) root.historyData = root.appData.history
        if (root.appData && root.appData.freshness) root.freshnessData = root.appData.freshness
        root.loadFreshness()
        root.loadWishlist()
        if (root.appData && root.appData.startPage === "history") root.showPage("history")
        if (root.appData && root.appData.startPage === "wishlist") root.showPage("wishlist")
        if (root.appData && root.appData.startPage === "space") root.showPage("space")
    }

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
                    if (r.action === "detail" || r.action === "details") {
                        root.openDetails(r.package)
                    } else {
                        root.ask(r.action, r.package)
                        root.passwordText = r.password || ""
                        root.runPending()
                    }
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
            page: root.page,
            indexAvailable: !!(root.appData && root.appData.indexAvailable),
            packages: (root.appData && root.appData.packages || []).length,
            receipts: root.historyReceipts().length,
            chainOk: !!(root.historyData && root.historyData.chainOk),
            historyError: root.historyData && root.historyData.error ? root.historyData.error : null,
            detailPage: root.page === "detail",
            detailPackage: root.page === "detail" ? root.detailsPackage : "",
            detailsLoaded: !!(root.details && root.details.name)
        }))
        if (message === "history loaded" && root.historyData) {
            console.log("FLARIUM_STORE_HISTORY " + JSON.stringify({
                receipts: root.historyReceipts().length,
                chainOk: !!root.historyData.chainOk,
                chainMessage: root.historyData.chainMessage || "",
                chainProblems: root.historyData.chainProblems || [],
                error: root.historyData.error || null
            }))
        }
    }
    function historyReceipts() {
        return (root.historyData && root.historyData.receipts) ? root.historyData.receipts : []
    }
    function historyTime(t) {
        if (typeof t !== "number") return "—"
        return Qt.formatDateTime(new Date(t * 1000), "yyyy-MM-dd HH:mm")
    }
    function historyChange(r) {
        var from = (r.from === null || r.from === undefined || r.from === "") ? "—" : r.from
        var to = (r.to === null || r.to === undefined || r.to === "") ? "—" : r.to
        return from + " -> " + to
    }
    function historyReason(r) {
        return (r.reason === null || r.reason === undefined || r.reason === "") ? "—" : r.reason
    }
    function historyAction(a) {
        return a ? String(a).toUpperCase() : "?"
    }
    function showPage(p) {
        root.page = p
        root.planOpen = false
        if (p === "history") root.loadHistory()
        if (p === "wishlist") root.loadWishlist()
        if (p === "space") root.loadSpace()
    }
    // Update-check honesty card: same report as `flarium-store freshness`,
    // read from the local bridge. It only reads the local cache, so the
    // card can say when the index was checked but never that packages are
    // up to date -- upToDate stays null and the detail says so plainly.
    function loadFreshness() {
        if (!root.appData || !root.appData.bridgePort) return
        var port = root.appData.bridgePort
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + port + "/freshness")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                try {
                    root.freshnessData = JSON.parse(xhr.responseText)
                    root.logState("freshness loaded")
                } catch (e) {
                    root.freshnessData = {state: "unknown", freshness: "unknown", upToDate: null, headline: "Update check unknown", detail: "Bad reply from the Store backend, so the cached index age is unknown."}
                }
            } else {
                root.freshnessData = {state: "unknown", freshness: "unknown", upToDate: null, headline: "Update check unknown", detail: "Could not reach the Store backend (HTTP " + xhr.status + "), so the cached index age is unknown."}
            }
        }
        xhr.send()
    }
    function freshnessHeadline() {
        return (root.freshnessData && root.freshnessData.headline) ? root.freshnessData.headline : "Update check unknown"
    }
    function freshnessDetail() {
        return (root.freshnessData && root.freshnessData.detail) ? root.freshnessData.detail : ""
    }
    function freshnessDotColor() {
        var f = root.freshnessData ? root.freshnessData.freshness : "unknown"
        if (f === "fresh") return "#7fd6a0"
        if (f === "aging") return "#ffb27a"
        if (f === "stale" || f === "never") return "#f2762e"
        return "#a9ddf5"
    }
    // Wishlist reads and writes the same wishlist.json in the user state dir
    // that `flarium-store wishlist` uses, over the local Store bridge only.
    // Nothing here calls the network or installs a package.
    function loadWishlist() {
        if (!root.appData || !root.appData.bridgePort) return
        var port = root.appData.bridgePort
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + port + "/wishlist")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                try {
                    root.wishlistData = JSON.parse(xhr.responseText)
                    root.logState("wishlist loaded")
                } catch (e) {
                    root.wishlistData = {ok: false, packages: [], error: "Wishlist failed: bad reply from the Store backend"}
                }
            } else {
                root.wishlistData = {ok: false, packages: [], error: "Wishlist failed: could not reach the Store backend (HTTP " + xhr.status + ")"}
            }
            if (root.wishlistData && root.wishlistData.error) root.logState(root.wishlistData.error)
        }
        xhr.send()
    }
    function wishlistPackages() {
        return (root.wishlistData && root.wishlistData.packages) ? root.wishlistData.packages : []
    }
    function wishlistError() {
        return (root.wishlistData && root.wishlistData.error) ? root.wishlistData.error : ""
    }
    function wishlistCount() {
        return root.wishlistPackages().length
    }
    function wishlistState(row) {
        if (!row) return ""
        if (row.installed) return "Installed"
        if (row.inIndex === false) return "Not in the cached index"
        return "Not installed"
    }
    function isWishlisted(pkg) {
        if (!pkg) return false
        var list = root.wishlistPackages()
        for (var i = 0; i < list.length; i++) {
            if (list[i].name === pkg) return true
        }
        return false
    }
    function changeWishlist(action, pkg) {
        if (!pkg || root.wishlistBusy) return
        if (!root.appData || !root.appData.bridgePort) {
            root.statusOk = false
            root.statusText = "Wishlist needs the Store backend."
            return
        }
        root.wishlistBusy = true
        var port = root.appData.bridgePort
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + port + "/wishlist")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.wishlistBusy = false
            if (xhr.status !== 200) {
                root.statusOk = false
                root.statusText = "Wishlist failed: could not reach the Store backend (HTTP " + xhr.status + ")"
                root.logState(root.statusText)
                return
            }
            try {
                var r = JSON.parse(xhr.responseText)
                root.wishlistData = {ok: !!r.ok, packages: r.packages || [], error: r.ok ? null : (r.error || "Wishlist failed.")}
                if (r.ok) {
                    root.statusOk = true
                    root.statusText = r.message || (action === "add" ? ("Saved " + pkg + " for later.") : ("Removed " + pkg + " from your wishlist."))
                } else {
                    root.statusOk = false
                    root.statusText = r.error || "Wishlist failed."
                }
            } catch (e) {
                root.statusOk = false
                root.statusText = "Wishlist failed: bad reply from the Store backend"
            }
            root.lastResult = root.statusText
            root.logState(root.statusText)
        }
        xhr.send(JSON.stringify({token: root.appData.bridgeToken, action: action, package: pkg}))
    }
    function toggleDetailsWishlist() {
        var pkg = root.details && root.details.name ? root.details.name : root.detailsPackage
        if (!pkg) return
        if (root.isWishlisted(pkg)) root.changeWishlist("remove", pkg)
        else root.changeWishlist("add", pkg)
    }
    function sizeText(n) {
        if (typeof n !== "number" || n < 0) return "Not recorded by AirCake."
        var units = ["B", "KB", "MB", "GB", "TB"], v = n, u = 0
        while (v >= 1000 && u < units.length - 1) { v /= 1000; u++ }
        if (u === 0) return n + " B"
        return (v % 1 < 0.05 ? Math.round(v) : v.toFixed(1)) + " " + units[u]
    }
    // Card size line: only the halves AirCake recorded; "" when neither,
    // so the card never invents a size before install.
    function cardSize(p) {
        var parts = []
        if (typeof p.downloadSize === "number") parts.push(root.sizeText(p.downloadSize) + " download")
        if (typeof p.installedSize === "number") parts.push(root.sizeText(p.installedSize) + " installed")
        return parts.join(", ")
    }
    function listText(list, emptyText) {
        if (!list || !list.length) return emptyText
        return list.join(", ")
    }
    function detailRows() {
        var d = root.details || {}
        var rows = []
        rows.push({label: "Description", value: d.description ? d.description : "No description recorded by AirCake."})
        rows.push({label: "License", value: d.license ? d.license : "No license recorded by AirCake."})
        rows.push({label: "Installed", value: d.installed ? ("Yes, version " + (d.installedVersion || d.version || "unknown")) : "Not installed"})
        rows.push({label: "Installed size", value: root.sizeText(d.installedSize)})
        rows.push({label: "Download size", value: root.sizeText(d.downloadSize)})
        rows.push({label: "Pulls in", value: root.listText(d.pullsIn, "Nothing else is pulled in.")})
        var needed
        if (d.neededBy === null || d.neededBy === undefined) {
            needed = "AirCake could not answer which packages need it."
        } else if (!d.installed) {
            needed = "Not installed, so no installed package needs it."
        } else {
            needed = root.listText(d.neededBy, "No installed package needs it.")
        }
        rows.push({label: "Needed by", value: needed})
        rows.push({label: "Conflicts", value: root.listText(d.conflicts, "No conflicts with installed packages reported.")})
        rows.push({label: "Source", value: d.source ? d.source : "No source recorded by AirCake."})
        if (Array.isArray(d.files)) {
            rows.push({label: "Files", value: d.files.length ? ("" + d.files.length + " recorded file(s)") : "No files recorded."})
        }
        return rows
    }
    function openDetails(pkg) {
        if (!pkg) return
        root.detailsPackage = pkg
        root.details = ({})
        root.detailsError = ""
        root.detailsLoading = true
        root.page = "detail"
        root.planOpen = false
        root.logState("details loading " + pkg)
        if (!root.appData || !root.appData.bridgePort) {
            root.detailsLoading = false
            root.detailsError = "Details need the Store backend."
            return
        }
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + root.appData.bridgePort + "/info?package=" + encodeURIComponent(pkg))
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.detailsLoading = false
            if (xhr.status === 200) {
                try {
                    root.details = JSON.parse(xhr.responseText)
                    console.log("FLARIUM_STORE_DETAIL " + JSON.stringify({
                        package: root.details.name || pkg,
                        version: root.details.version || "",
                        installed: !!root.details.installed,
                        license: root.details.license || null,
                        source: root.details.source || null,
                        files: (root.details.files || []).length
                    }))
                    root.logState("details loaded")
                } catch (e) {
                    root.detailsError = "AirCake details could not be read: bad reply from the Store backend."
                    root.logState(root.detailsError)
                }
            } else {
                var msg = "AirCake could not read details for " + pkg + "."
                try {
                    var parsed = JSON.parse(xhr.responseText)
                    if (parsed && parsed.error) msg = parsed.error
                } catch (e) {}
                root.detailsError = msg
                root.logState(root.detailsError)
            }
        }
        xhr.send()
    }
    function backToList() {
        root.planOpen = false
        root.page = "packages"
    }
    function openPlan(pkg) {
        if (!pkg || root.busy) return
        root.planPackage = pkg
        root.planData = null
        root.planError = ""
        root.planLoading = true
        root.planOpen = true
        root.logState("plan loading " + pkg)
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + root.appData.bridgePort + "/plan?package=" + encodeURIComponent(pkg))
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.planLoading = false
            if (xhr.status === 200) {
                try {
                    root.planData = JSON.parse(xhr.responseText)
                    root.logState("plan loaded " + pkg)
                } catch (e) {
                    root.planError = "AirCake's install plan could not be read: bad reply from the Store backend."
                    root.logState(root.planError)
                }
            } else {
                var msg = "AirCake could not make an install plan for " + pkg + "."
                try {
                    var parsed = JSON.parse(xhr.responseText)
                    if (parsed && parsed.error) msg = parsed.error
                } catch (e) {}
                root.planError = msg
                root.logState(root.planError)
            }
        }
        xhr.send()
    }
    function closePlan() {
        root.planOpen = false
        root.planLoading = false
        root.planData = null
        root.planError = ""
    }
    function confirmPlanInstall() {
        if (!root.planData || !root.planData.fit || !root.planData.fit.ok) return
        var pkg = root.planPackage
        root.closePlan()
        root.ask("install", pkg)
    }
    function packageAction(pkg) {
        if (root.busy) return
        var list = (root.appData && root.appData.packages) || []
        var installed = false
        for (var i = 0; i < list.length; i++) {
            if (list[i].name === pkg) installed = !!list[i].installed
        }
        if (root.details && root.details.name === pkg) installed = !!root.details.installed
        if (installed) root.ask("remove", pkg)
        else root.openPlan(pkg)
    }
    function planPackages() {
        return (root.planData && root.planData.packages) ? root.planData.packages : []
    }
    function planIssues() {
        if (!root.planData || !root.planData.fit || !root.planData.fit.issues) return ""
        return root.planData.fit.issues.join("; ")
    }
    function freeSpaceText(fs) {
        if (!fs) return "Not recorded by AirCake."
        var parts = []
        for (var key in fs) parts.push(key + ": " + root.sizeText(fs[key]))
        return parts.length ? parts.join("; ") : "Not recorded by AirCake."
    }
    // Space page: rows come from the Store bridge, which builds them from
    // the same report as `flarium-store space`. The page never sorts or
    // invents sizes; it only shows the rows in the order it receives.
    function loadSpace() {
        if (!root.appData || !root.appData.bridgePort) {
            root.spaceError = "Space needs the Store backend."
            return
        }
        root.spaceLoading = true
        root.spaceError = ""
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + root.appData.bridgePort + "/space?top=" + root.spaceTop)
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            root.spaceLoading = false
            if (xhr.status === 200) {
                try {
                    root.spaceData = JSON.parse(xhr.responseText)
                    root.logState("space loaded")
                } catch (e) {
                    root.spaceError = "Space failed: bad reply from the Store backend"
                    root.logState(root.spaceError)
                }
            } else {
                root.spaceError = "Space failed: could not reach the Store backend (HTTP " + xhr.status + ")"
                root.logState(root.spaceError)
            }
        }
        xhr.send()
    }
    function setSpaceTop(n) {
        root.spaceTop = n
        root.loadSpace()
    }
    function spaceRows() {
        return (root.spaceData && root.spaceData.ranked) ? root.spaceData.ranked : []
    }
    function spaceUnrecorded() {
        return (root.spaceData && root.spaceData.unrecorded) ? root.spaceData.unrecorded : []
    }
    function spaceRankedCount() {
        if (root.spaceData && typeof root.spaceData.rankedCount === "number") return root.spaceData.rankedCount
        return root.spaceRows().length
    }
    function spaceRemaining() {
        return Math.max(0, root.spaceRankedCount() - root.spaceRows().length)
    }
    function spaceLoadError() {
        if (root.spaceError !== "") return root.spaceError
        if (root.spaceData && root.spaceData.error) return root.spaceData.error
        return ""
    }
    function spaceTotalText() {
        if (!root.spaceData || typeof root.spaceData.totalRecordedBytes !== "number") return "Not recorded by AirCake."
        return root.sizeText(root.spaceData.totalRecordedBytes)
    }
    function spaceFreeSpaceText() {
        return root.freeSpaceText(root.spaceData ? root.spaceData.freeSpace : null)
    }
    function spaceFreeSpaceError() {
        return (root.spaceData && root.spaceData.freeSpaceError) ? root.spaceData.freeSpaceError : ""
    }
    function spaceShare(row) {
        return (row && typeof row.sharePercent === "number") ? row.sharePercent.toFixed(1) + "%" : "-"
    }
    function fitText() {
        if (!root.planData || !root.planData.fit) return "AirCake did not report whether this install fits."
        var fit = root.planData.fit
        if (!fit.ok) return "AirCake would refuse this install: " + root.planIssues()
        var unknown = fit.unknown_sizes || []
        if (unknown.length) return "Fit: ok, but AirCake has no size for " + unknown.join(", ") + "; space is not fully checked."
        return "Fit: ok. AirCake says this will fit."
    }
    function loadHistory() {
        if (!root.appData || !root.appData.bridgePort) return
        var port = root.appData.bridgePort
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + port + "/history")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                try {
                    root.historyData = JSON.parse(xhr.responseText)
                    root.logState("history loaded")
                } catch (e) {
                    var msg = "History failed: bad reply from the Store backend"
                    root.historyData = {receipts: [], chainOk: false, chainMessage: msg, chainProblems: [], error: msg}
                    root.logState(msg)
                }
            } else {
                var msg = "History failed: could not reach the Store backend (HTTP " + xhr.status + ")"
                root.historyData = {receipts: [], chainOk: false, chainMessage: msg, chainProblems: [], error: msg}
                root.logState(msg)
            }
        }
        xhr.send()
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
                    if (r.freshness) root.freshnessData = r.freshness
                    root.appData = {
                        indexAvailable: !!r.indexAvailable,
                        freshness: r.freshness || root.freshnessData,
                        packages: r.packages || [],
                        bridgePort: port,
                        bridgeToken: root.appData.bridgeToken,
                        autotest: false,
                        autotestDelay: root.appData.autotestDelay || 1200
                    }
                    if (r.history) root.historyData = r.history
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
                Rectangle {
                    width: 112; height: 34; radius: 6
                    color: (root.page === "packages" || root.page === "detail") ? "#f2762e" : "#14364e"
                    border.color: "#a9ddf5"; border.width: 1
                    Text { anchors.centerIn: parent; text: "PACKAGES"; color: (root.page === "packages" || root.page === "detail") ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; onClicked: root.showPage("packages") }
                }
                Rectangle {
                    width: 112; height: 34; radius: 6
                    color: root.page === "history" ? "#f2762e" : "#14364e"
                    border.color: "#a9ddf5"; border.width: 1
                    Text { anchors.centerIn: parent; text: "HISTORY"; color: root.page === "history" ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; onClicked: root.showPage("history") }
                }
                Rectangle {
                    width: 150; height: 34; radius: 6
                    color: root.page === "wishlist" ? "#f2762e" : "#14364e"
                    border.color: "#a9ddf5"; border.width: 1
                    Text { anchors.centerIn: parent; text: "WISHLIST (" + root.wishlistCount() + ")"; color: root.page === "wishlist" ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; onClicked: root.showPage("wishlist") }
                }
                Rectangle {
                    width: 96; height: 34; radius: 6
                    color: root.page === "space" ? "#f2762e" : "#14364e"
                    border.color: "#a9ddf5"; border.width: 1
                    Text { anchors.centerIn: parent; text: "SPACE"; color: root.page === "space" ? "#0f2b3d" : "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; onClicked: root.showPage("space") }
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    visible: root.page === "packages"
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
                    visible: root.page === "packages"
                    width: 130; height: 36; radius: 4
                    color: root.appData.indexAvailable ? "#1d4a66" : "#f2762e"
                    border.color: "#a9ddf5"
                    opacity: root.busy ? 0.5 : 1.0
                    Text { anchors.centerIn: parent; text: "FETCH INDEX"; color: root.appData.indexAvailable ? "#fff7ed" : "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                    MouseArea { anchors.fill: parent; enabled: !root.busy; onClicked: root.ask("update", "") }
                }
            }

            Rectangle {
                visible: root.page === "packages"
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

            // Update-check honesty card: last-checked / never-checked,
            // straight from the bridge report, beside Fetch Index.
            Rectangle {
                visible: root.page === "packages"
                Layout.fillWidth: true; height: 58; radius: 8; color: "#102f45"; border.color: "#2a5a7a"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 12
                    Rectangle { width: 14; height: 14; radius: 7; color: root.freshnessDotColor() }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { text: root.freshnessHeadline(); color: "#fff7ed"; font.pixelSize: 14; font.bold: true }
                        Text { text: root.freshnessDetail(); color: "#b9d2e0"; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
                    }
                    Text { text: "LOCAL CACHE ONLY"; color: "#a9ddf5"; font.pixelSize: 10; font.bold: true }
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

            // Details page: every field comes from AirCake; Back or Esc returns
            // to the package list. INSTALL / REMOVE runs the same action path.
            Rectangle {
                visible: root.page === "detail"
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#8FD4F5"
                border.width: 1
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 10
                    RowLayout {
                        spacing: 12
                        Rectangle {
                            width: 90; height: 32; radius: 4
                            color: "#1d4a66"; border.color: "#8FD4F5"; border.width: 1
                            Text { anchors.centerIn: parent; text: "BACK"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.backToList() }
                        }
                        Text {
                            text: root.details && root.details.name
                                ? (root.details.name + "  " + (root.details.version || ""))
                                : root.detailsPackage
                            color: "#fff7ed"; font.pixelSize: 18; font.bold: true
                        }
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 168; height: 34; radius: 4
                            color: "#1d4a66"
                            border.color: "#8FD4F5"; border.width: 1
                            opacity: (root.wishlistBusy || root.busy) ? 0.5 : 1.0
                            Text {
                                anchors.centerIn: parent
                                text: root.isWishlisted(root.details && root.details.name ? root.details.name : root.detailsPackage)
                                    ? "REMOVE FROM WISHLIST" : "SAVE FOR LATER"
                                color: "#fff7ed"; font.bold: true; font.pixelSize: 12
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !root.wishlistBusy && !root.busy && !root.detailsLoading && !!(root.details && root.details.name)
                                onClicked: root.toggleDetailsWishlist()
                            }
                        }
                        Rectangle {
                            width: 104; height: 34; radius: 4
                            color: (root.details && root.details.installed) ? "#1d4a66" : "#F26B3A"
                            border.color: (root.details && root.details.installed) ? "#8FD4F5" : "#F26B3A"
                            opacity: root.busy ? 0.5 : 1.0
                            Text {
                                anchors.centerIn: parent
                                text: (root.details && root.details.installed) ? "REMOVE" : "INSTALL"
                                color: (root.details && root.details.installed) ? "#fff7ed" : "#0f2b3d"
                                font.bold: true; font.pixelSize: 12
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !root.busy && !root.detailsLoading && !!(root.details && root.details.name)
                                onClicked: root.packageAction(root.details.name)
                            }
                        }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2a5a7a" }
                    Text {
                        visible: root.detailsLoading
                        text: "Reading package details from AirCake..."
                        color: "#a9ddf5"; font.pixelSize: 13
                    }
                    Text {
                        visible: !root.detailsLoading && root.detailsError !== ""
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: root.detailsError
                        color: "#ffd6cf"; font.pixelSize: 13
                    }
                    Repeater {
                        model: (!root.detailsLoading && root.detailsError === "") ? root.detailRows() : []
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            spacing: 14
                            Text {
                                Layout.preferredWidth: 130
                                text: modelData.label
                                color: "#a9ddf5"; font.pixelSize: 13; font.bold: true
                            }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.value
                                color: "#fff7ed"; font.pixelSize: 13
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                    Text {
                        Layout.fillWidth: true
                        text: "Details and the install plan are read-only. Nothing changes until you confirm."
                        color: "#b9d2e0"; font.pixelSize: 11
                    }
                }
            }

            // Wishlist page: saved package names from wishlist.json with the
            // index state and a Remove button on each row. Read-only except
            // for wishlist add/remove; no install, no network call.
            Rectangle {
                visible: root.page === "wishlist" && root.wishlistError() !== ""
                Layout.fillWidth: true
                height: wishErrorCol.height + 20
                radius: 8
                color: "#5a1f1f"
                border.color: "#ff8a7a"
                border.width: 1
                ColumnLayout {
                    id: wishErrorCol
                    x: 12; y: 10
                    width: parent.width - 24
                    spacing: 4
                    Text {
                        text: "Cannot read saved wishlist"
                        color: "#ffd6cf"; font.pixelSize: 14; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: "#ffd6cf"; font.pixelSize: 12
                        text: root.wishlistError()
                    }
                }
            }
            Rectangle {
                visible: root.page === "wishlist" && root.wishlistError() === "" && root.wishlistCount() === 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                ColumnLayout {
                    anchors.centerIn: parent
                    width: parent.width * 0.7
                    spacing: 10
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        text: "No saved packages yet. Use Save for later on a package details page."
                        color: "#fff7ed"; font.pixelSize: 15
                    }
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        width: 140; height: 34; radius: 4
                        color: "#f2762e"; border.color: "#f2762e"
                        Text { anchors.centerIn: parent; text: "BROWSE"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                        MouseArea { anchors.fill: parent; onClicked: root.showPage("packages") }
                    }
                }
            }
            ListView {
                id: wishList
                visible: root.page === "wishlist" && root.wishlistError() === "" && root.wishlistCount() > 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 8
                model: root.wishlistPackages()
                delegate: Rectangle {
                    width: wishList.width
                    height: 62
                    radius: 8
                    color: "#14364e"
                    border.color: "#2a5a7a"
                    border.width: 1
                    RowLayout {
                        anchors.fill: parent; anchors.margins: 12; spacing: 14
                        Text {
                            Layout.fillWidth: true
                            text: modelData.name + (modelData.version ? "  " + modelData.version : "")
                            color: "#fff7ed"; font.pixelSize: 15; font.bold: true
                            elide: Text.ElideRight
                        }
                        Text {
                            text: "Saved in wishlist.json"
                            color: "#7f9fb3"; font.pixelSize: 11
                        }
                        Text {
                            text: root.wishlistState(modelData)
                            color: modelData.installed ? "#8fd4f5" : (modelData.inIndex === false ? "#ffb27a" : "#b9d2e0")
                            font.pixelSize: 12; font.bold: true
                        }
                        Rectangle {
                            width: 94; height: 32; radius: 4
                            color: "#1d4a66"; border.color: "#a9ddf5"; border.width: 1
                            opacity: root.wishlistBusy ? 0.5 : 1.0
                            Text { anchors.centerIn: parent; text: "REMOVE"; color: "#fff7ed"; font.bold: true; font.pixelSize: 11 }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !root.wishlistBusy
                                onClicked: root.changeWishlist("remove", modelData.name)
                            }
                        }
                    }
                }
            }
            Text {
                visible: root.page === "wishlist" && root.wishlistError() === ""
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: root.wishlistCount() + (root.wishlistCount() === 1 ? " saved package" : " saved packages")
                    + " in wishlist.json — saved locally, never uploaded, nothing installed"
            }

            // Space page: same rows as `flarium-store space`, biggest
            // recorded installed size first. Unrecorded packages are named
            // but not ranked. Total and free space sit at the top.
            Rectangle {
                visible: root.page === "space" && root.spaceLoadError() !== ""
                Layout.fillWidth: true
                height: spaceErrorCol.height + 20
                radius: 8
                color: "#5a1f1f"
                border.color: "#ff8a7a"
                border.width: 1
                ColumnLayout {
                    id: spaceErrorCol
                    x: 12; y: 10
                    width: parent.width - 24
                    spacing: 4
                    Text {
                        text: "Cannot read Space diet"
                        color: "#ffd6cf"; font.pixelSize: 14; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: "#ffd6cf"; font.pixelSize: 12
                        text: root.spaceLoadError()
                    }
                }
            }
            Rectangle {
                visible: root.page === "space" && root.spaceLoadError() === ""
                Layout.fillWidth: true
                height: spaceHead.height + 24
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                border.width: 1
                ColumnLayout {
                    id: spaceHead
                    x: 14; y: 12
                    width: parent.width - 28
                    spacing: 8
                    RowLayout {
                        spacing: 24
                        Text {
                            text: "Total installed size (recorded): " + root.spaceTotalText()
                            color: "#fff7ed"; font.pixelSize: 15; font.bold: true
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "Free space: " + root.spaceFreeSpaceText()
                            color: "#a9ddf5"; font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                    }
                    RowLayout {
                        spacing: 10
                        Text {
                            text: "Show biggest:"
                            color: "#b9d2e0"; font.pixelSize: 12
                        }
                        Repeater {
                            model: [5, 10, 20]
                            delegate: Rectangle {
                                width: 72; height: 30; radius: 4
                                color: root.spaceTop === modelData ? "#f2762e" : "#1d4a66"
                                border.color: "#a9ddf5"; border.width: 1
                                Text {
                                    anchors.centerIn: parent
                                    text: "TOP " + modelData
                                    color: root.spaceTop === modelData ? "#0f2b3d" : "#fff7ed"
                                    font.bold: true; font.pixelSize: 11
                                }
                                MouseArea { anchors.fill: parent; onClicked: root.setSpaceTop(modelData) }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        Text {
                            visible: root.spaceLoading
                            text: "Reading db.json..."
                            color: "#a9ddf5"; font.pixelSize: 12
                        }
                    }
                    Text {
                        visible: root.spaceFreeSpaceError() !== ""
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: "#ffb27a"; font.pixelSize: 11
                        text: "AirCake could not report free space: " + root.spaceFreeSpaceError()
                    }
                }
            }
            Rectangle {
                visible: root.page === "space" && root.spaceLoadError() === ""
                    && !root.spaceLoading && root.spaceRows().length === 0 && root.spaceUnrecorded().length === 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                Text {
                    anchors.centerIn: parent
                    text: "No installed packages recorded yet."
                    color: "#fff7ed"; font.pixelSize: 15
                }
            }
            ListView {
                id: spaceList
                visible: root.page === "space" && root.spaceLoadError() === "" && root.spaceRows().length > 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 8
                model: root.spaceRows()
                delegate: Rectangle {
                    width: spaceList.width
                    height: 54
                    radius: 8
                    color: "#14364e"
                    border.color: "#2a5a7a"
                    border.width: 1
                    RowLayout {
                        anchors.fill: parent; anchors.margins: 12; spacing: 14
                        Text {
                            Layout.fillWidth: true
                            text: modelData.name + "  " + (modelData.version || "")
                            color: "#fff7ed"; font.pixelSize: 15; font.bold: true
                            elide: Text.ElideRight
                        }
                        Text {
                            text: root.sizeText(modelData.installedBytes) + " installed"
                            color: "#fff7ed"; font.pixelSize: 14
                        }
                        Text {
                            text: root.spaceShare(modelData)
                            color: "#a9ddf5"; font.pixelSize: 13
                        }
                    }
                }
            }
            Text {
                visible: root.page === "space" && root.spaceLoadError() === "" && root.spaceRemaining() > 0
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: "... and " + root.spaceRemaining() + " more with a recorded size (choose TOP 5, 10 or 20)"
            }
            Rectangle {
                visible: root.page === "space" && root.spaceLoadError() === "" && root.spaceUnrecorded().length > 0
                Layout.fillWidth: true
                height: spaceUnrecCol.height + 22
                radius: 8
                color: "#14364e"
                border.color: "#ffb27a"
                border.width: 1
                ColumnLayout {
                    id: spaceUnrecCol
                    x: 14; y: 10
                    width: parent.width - 28
                    spacing: 4
                    Text {
                        text: "No recorded installed size (not ranked)"
                        color: "#ffb27a"; font.pixelSize: 13; font.bold: true
                    }
                    Repeater {
                        model: root.spaceUnrecorded()
                        delegate: Text {
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            color: "#b9d2e0"; font.pixelSize: 12
                            text: modelData + " — unrecorded"
                        }
                    }
                }
            }

            // History page: chain state, read errors, then receipts newest first.
            Rectangle {
                visible: root.page === "history"
                Layout.fillWidth: true
                height: chainCol.height + 24
                radius: 8
                color: (root.historyData && root.historyData.chainOk) ? "#173f2f" : "#5a1f1f"
                border.color: (root.historyData && root.historyData.chainOk) ? "#7fd6a0" : "#ff8a7a"
                border.width: 1
                ColumnLayout {
                    id: chainCol
                    x: 14; y: 12
                    width: parent.width - 28
                    spacing: 4
                    Text {
                        text: (root.historyData && root.historyData.chainOk)
                            ? "Ember Receipts chain intact"
                            : "History untrusted — receipt chain check failed"
                        color: (root.historyData && root.historyData.chainOk) ? "#d8ffe6" : "#ffd6cf"
                        font.pixelSize: 15; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: (root.historyData && root.historyData.chainOk) ? "#b9f0ce" : "#ffd6cf"
                        font.pixelSize: 12
                        text: (root.historyData && root.historyData.chainProblems && root.historyData.chainProblems.length)
                            ? root.historyData.chainProblems.join("\n")
                            : ((root.historyData && root.historyData.chainMessage) || "Checking receipt chain...")
                    }
                }
            }
            Rectangle {
                visible: root.page === "history" && !!(root.historyData && root.historyData.error)
                Layout.fillWidth: true
                height: histErrorCol.height + 20
                radius: 8
                color: "#5a1f1f"
                border.color: "#ff8a7a"
                border.width: 1
                ColumnLayout {
                    id: histErrorCol
                    x: 12; y: 10
                    width: parent.width - 24
                    spacing: 4
                    Text {
                        text: "Cannot read Ember Receipt history"
                        color: "#ffd6cf"; font.pixelSize: 14; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: "#ffd6cf"; font.pixelSize: 12
                        text: (root.historyData && root.historyData.error) ? root.historyData.error : ""
                    }
                }
            }
            Rectangle {
                visible: root.page === "history" && root.historyReceipts().length === 0 && !(root.historyData && root.historyData.error)
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: "#14364e"
                border.color: "#2a5a7a"
                ColumnLayout {
                    anchors.centerIn: parent
                    width: parent.width * 0.7
                    spacing: 8
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: "No Ember Receipts yet"
                        color: "#fff7ed"; font.pixelSize: 18; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        text: "Install, upgrade or remove a package and AirCake writes a receipt here."
                        color: "#b9d2e0"; font.pixelSize: 13
                    }
                }
            }
            ListView {
                id: historyList
                visible: root.page === "history" && root.historyReceipts().length > 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 8
                model: root.historyReceipts()
                delegate: Rectangle {
                    width: historyList.width
                    height: histRow.height + 20
                    radius: 8
                    color: "#14364e"
                    border.color: "#2a5a7a"
                    border.width: 1
                    ColumnLayout {
                        id: histRow
                        x: 14; y: 10
                        width: parent.width - 28
                        spacing: 4
                        RowLayout {
                            spacing: 12
                            Text { text: "#" + (modelData.seq !== undefined ? modelData.seq : "?"); color: "#ffb27a"; font.bold: true; font.pixelSize: 14 }
                            Text { text: root.historyAction(modelData.action); color: "#fff7ed"; font.bold: true; font.pixelSize: 14 }
                            Text { text: modelData.package || "?"; color: "#fff7ed"; font.pixelSize: 14 }
                            Text { text: root.historyChange(modelData); color: "#a9ddf5"; font.pixelSize: 13 }
                            Item { Layout.fillWidth: true }
                            Text { text: root.historyTime(modelData.time); color: "#b9d2e0"; font.pixelSize: 12 }
                        }
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            color: "#b9d2e0"; font.pixelSize: 12
                            text: "Reason: " + root.historyReason(modelData)
                        }
                    }
                }
            }
            Text {
                visible: root.page === "history"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: root.historyReceipts().length + (root.historyReceipts().length === 1 ? " receipt" : " receipts")
            }

            ListView {
                id: grid
                visible: root.page === "packages"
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
                    MouseArea {
                        anchors.fill: parent
                        onClicked: {
                            root.selected = modelData.name
                            root.openDetails(modelData.name)
                        }
                    }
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
                            // Offline badge is tri-state: null/undefined means no
                            // permissions were recorded, so show nothing rather
                            // than guess. Only a recorded verdict gets words.
                            Text {
                                visible: modelData.offline === true || modelData.offline === false
                                text: modelData.offline === true ? "Works offline" : "Needs network"
                                color: modelData.offline === true ? "#8fd4f5" : "#ffb27a"
                                font.pixelSize: 11; font.bold: true
                            }
                            Text {
                                visible: root.cardSize(modelData) !== ""
                                text: root.cardSize(modelData)
                                color: "#b9d2e0"
                                font.pixelSize: 11
                            }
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
                                    root.packageAction(modelData.name)
                                }
                            }
                        }
                    }
                }
            }
            Text {
                visible: root.page === "packages"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                color: "#b9d2e0"; font.pixelSize: 12
                text: ((root.appData && root.appData.packages || []).length) + " packages known"
            }
        }

        // Install plan: read-only preview shown before the password prompt.
        // It lists what would be added, the sizes and the free space, and
        // shows AirCake's refusal line with only CLOSE when it would refuse.
        Rectangle {
            id: planModal
            visible: root.planOpen
            anchors.fill: parent
            color: "#b00f2b3d"
            Rectangle {
                width: 640; height: 470; radius: 10
                anchors.centerIn: parent
                color: "#14364e"; border.color: "#8FD4F5"; border.width: 2
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 10
                    Text {
                        text: "Install plan for " + root.planPackage
                        color: "#ffb27a"; font.pixelSize: 18; font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        text: "Read-only preview from AirCake. Nothing is written until you press INSTALL and enter your password."
                        color: "#b9d2e0"; font.pixelSize: 12
                    }
                    Text {
                        visible: root.planLoading
                        text: "Reading the plan from AirCake..."
                        color: "#a9ddf5"; font.pixelSize: 13
                    }
                    Text {
                        visible: !root.planLoading && root.planError !== ""
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        text: root.planError
                        color: "#ffd6cf"; font.pixelSize: 13
                    }
                    ColumnLayout {
                        visible: !root.planLoading && root.planError === "" && !!root.planData
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Packages that would be added:"; color: "#a9ddf5"; font.pixelSize: 13; font.bold: true }
                        Text {
                            visible: root.planPackages().length === 0
                            text: "Nothing would be added."
                            color: "#fff7ed"; font.pixelSize: 13
                        }
                        ListView {
                            visible: root.planPackages().length > 0
                            Layout.fillWidth: true
                            height: Math.min(150, Math.max(24, root.planPackages().length * 24))
                            clip: true
                            spacing: 2
                            model: root.planPackages()
                            delegate: Text {
                                width: parent ? parent.width : 0
                                elide: Text.ElideRight
                                color: "#fff7ed"; font.pixelSize: 13
                                text: "  " + modelData.name + " " + (modelData.version || "unknown")
                                    + " (" + (modelData.reason || "?") + ")  download " + root.sizeText(modelData.download_bytes)
                                    + ", unpacked " + root.sizeText(modelData.unpacked_bytes)
                            }
                        }
                        Text {
                            text: "Total download: " + root.sizeText(root.planData.total_download_bytes)
                            color: "#fff7ed"; font.pixelSize: 13
                        }
                        Text {
                            text: "Total unpacked: " + root.sizeText(root.planData.total_unpacked_bytes)
                            color: "#fff7ed"; font.pixelSize: 13
                        }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.Wrap
                            text: "Free space: " + root.freeSpaceText(root.planData.free_space)
                            color: "#fff7ed"; font.pixelSize: 13
                        }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.Wrap
                            text: root.fitText()
                            color: (root.planData.fit && root.planData.fit.ok) ? "#d8ffe6" : "#ffd6cf"
                            font.pixelSize: 13; font.bold: true
                        }
                    }
                    Item { Layout.fillHeight: true }
                    RowLayout {
                        spacing: 12
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 100; height: 34; radius: 4; color: "#1d4a66"; border.color: "#a9ddf5"
                            Text { anchors.centerIn: parent; text: "CLOSE"; color: "#fff7ed"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.closePlan() }
                        }
                        Rectangle {
                            visible: !root.planLoading && root.planError === "" && !!root.planData
                                && !!(root.planData.fit && root.planData.fit.ok)
                            width: 110; height: 34; radius: 4; color: "#F26B3A"
                            Text { anchors.centerIn: parent; text: "INSTALL"; color: "#0f2b3d"; font.bold: true; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.confirmPlanInstall() }
                        }
                    }
                }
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
                            MouseArea { anchors.fill: parent; onClicked: root.runPending() }
                        }
                    }
                }
            }
        }
    }
}
