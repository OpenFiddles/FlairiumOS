// SPDX-FileCopyrightText: 2023 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later
// Flarium override (2026-12-12): solid OpenFiddles styling only -- ink #0f2b3d,
// sky #a9ddf5, fiery #f2762e, cream #fff7ed; no liquid glass, translucency or blur.
// Logic, models and gestures are stock Folio, unchanged. This package
// shadows the stock copy from /usr/local/share/plasma/plasmoids; no fork.

import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import QtQuick.Controls as QQC2

import org.kde.kirigami 2.20 as Kirigami

import org.kde.plasma.private.mobileshell as MobileShell
import org.kde.private.mobile.homescreen.folio 1.0 as Folio

MobileShell.BaseItem {
    id: root
    property Folio.HomeScreen folio

    property Folio.FolioApplicationFolder folder
    property bool inFolderTitleEditMode: false

    Connections {
        target: folio.HomeScreenState

        function onLeftCurrentFolder() {
            root.inFolderTitleEditMode = false;
        }
    }

    background: Rectangle {
        color: 'transparent'
        TapHandler {
            onTapped: {
                root.close()
            }
        }
    }

    Component {
        id: folderTitleEdit

        TextEdit {
            text: root.folder ? root.folder.name : ""
            color: "#fff7ed"
            selectByMouse: true
            wrapMode: TextEdit.Wrap
            horizontalAlignment: TextEdit.AlignHCenter

            Component.onCompleted: {
                forceActiveFocus();
                cursorPosition = text.length;
            }

            font.weight: Font.Bold
            font.pointSize: 18

            onTextChanged: {
                if (text.includes('\n')) {
                    // exit text edit mode when new line is entered
                    root.inFolderTitleEditMode = false;
                } else if (root.folder) {
                    root.folder.name = text;
                }
            }
            onEditingFinished: root.inFolderTitleEditMode = false
        }
    }

    Component {
        id: folderTitleLabel

        QQC2.Label {
            text: root.folder ? root.folder.name : ""
            color: "#fff7ed"
            style: Text.Normal
            styleColor: "transparent"
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.MarkdownText

            elide: Text.ElideRight
            wrapMode: Text.Wrap
            maximumLineCount: 2

            font.weight: Font.Bold
            font.pointSize: 18

            MouseArea {
                anchors.fill: parent
                onClicked: root.inFolderTitleEditMode = true
            }
        }
    }

    // folder title
    contentItem: Loader {
        Layout.alignment: Qt.AlignVCenter
        Layout.fillWidth: true
        sourceComponent: root.inFolderTitleEditMode ? folderTitleEdit : folderTitleLabel
    }
}
