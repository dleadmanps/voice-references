// Voice References — the reference picker popup.
// Copyright (C) 2026 dleadmanps
// SPDX-License-Identifier: GPL-3.0-or-later
//
// A card of numbered thumbnails that floats over the focused monitor. It never
// takes keyboard focus, so dictation keeps typing into the terminal while it is
// up, and only the card takes clicks; the rest of the screen passes through.
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Item {
  id: root

  property var shell: null

  readonly property string runtimeDir: (Quickshell.env("XDG_RUNTIME_DIR") || "") !== ""
    ? Quickshell.env("XDG_RUNTIME_DIR") + "/voice-references" : ""
  readonly property string cacheDir: (Quickshell.env("XDG_CACHE_HOME") || ((Quickshell.env("HOME") || "") + "/.cache"))
    + "/voice-references"

  property var current: Model.emptyState()
  property var clicked: []
  property string dismissedSession: ""
  readonly property bool opened: current.open && current.session !== dismissedSession

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function applyState(text) {
    var next = Model.parseState(text, root.cacheDir)
    if (next.session !== root.current.session) root.clicked = []
    root.current = next
  }

  function toggle(n) {
    root.clicked = Model.toggle(root.clicked, n)
    clickedFile.setText(JSON.stringify({ session: root.current.session, picks: root.clicked }) + "\n")
  }

  FileView {
    id: stateFile
    path: root.runtimeDir !== "" ? root.runtimeDir + "/state.json" : ""
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.applyState(text())
    onLoadFailed: root.current = Model.emptyState()
  }

  FileView {
    id: clickedFile
    path: root.runtimeDir !== "" ? root.runtimeDir + "/clicked.json" : ""
    printErrors: false
  }

  ShellIpc {
    target: "voice-references"
    function refresh(): string {
      stateFile.reload()
      return "ok"
    }
    function close(): string {
      root.dismissedSession = root.current.session
      return "ok"
    }
  }

  // Close when the desktop locks; references are not for the lock screen.
  Connections {
    target: root.shell
    ignoreUnknownSignals: true
    function onSessionLockedChanged() {
      if (root.shell && root.shell.sessionLocked) root.dismissedSession = root.current.session
    }
  }

  OverlayWindow {
    id: window
    shown: root.opened
    shownKeyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.namespace: "voice-references"
    mask: Region { item: card }

    Rectangle {
      id: card

      readonly property int columns: Model.columnsFor(root.current.items.length)
      readonly property int tile: Style.space(150)
      readonly property int gap: Style.space(8)
      readonly property int pad: Style.space(14)

      anchors.right: parent.right
      anchors.top: parent.top
      anchors.rightMargin: Style.space(24)
      anchors.topMargin: Style.space(56)
      width: columns * tile + (columns - 1) * gap + pad * 2
      height: Math.min(parent.height - Style.space(96), column.implicitHeight + pad * 2)
      radius: Style.cornerRadius
      color: Commons.Color.popups.background
      border.color: Commons.Color.popups.border
      border.width: Math.max(1, Style.normalBorderWidth)
      clip: true

      opacity: root.opened ? 1 : 0
      scale: root.opened ? 1 : 0.97
      Behavior on opacity { NumberAnimation { duration: Style.duration(root.opened ? 180 : 120); easing.type: Easing.OutCubic } }
      Behavior on scale {
        NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut }
      }

      Column {
        id: column
        x: card.pad
        y: card.pad
        width: card.width - card.pad * 2
        spacing: Style.space(10)

        Item {
          width: parent.width
          height: Math.max(heading.implicitHeight, closeButton.height)

          Column {
            id: heading
            anchors.left: parent.left
            anchors.right: closeButton.left
            anchors.rightMargin: Style.space(8)
            spacing: Style.space(2)

            Text {
              width: parent.width
              textFormat: Text.PlainText
              elide: Text.ElideRight
              text: strings.t("title").arg(root.current.subject)
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.title
              font.bold: true
            }
            Text {
              width: parent.width
              textFormat: Text.PlainText
              wrapMode: Text.WordWrap
              text: root.clicked.length > 0
                ? strings.t("hint.clicked").arg(root.clicked.join(", "))
                : strings.t("hint")
              color: Commons.Color.muted
              font.family: Style.font.family
              font.pixelSize: Style.font.bodySmall
            }
          }

          Rectangle {
            id: closeButton
            anchors.right: parent.right
            anchors.top: parent.top
            width: Style.space(24)
            height: width
            radius: Style.cornerRadius
            color: closeArea.containsMouse ? Style.hoverFill : "transparent"
            Text {
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: "\u{F0156}"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.title
            }
            MouseArea {
              id: closeArea
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: root.dismissedSession = root.current.session
            }
          }
        }

        Flickable {
          width: parent.width
          height: Math.min(grid.implicitHeight, card.parent ? card.parent.height - Style.space(200) : grid.implicitHeight)
          contentHeight: grid.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds

          Grid {
            id: grid
            columns: card.columns
            spacing: card.gap

            Repeater {
              model: root.current.items

              delegate: Rectangle {
                id: tileItem
                required property var modelData
                readonly property bool picked: root.clicked.indexOf(modelData.n) >= 0

                width: card.tile
                height: card.tile
                radius: Style.cornerRadius
                color: Style.normalFill
                border.color: picked ? Commons.Color.accent : (tileArea.containsMouse ? Style.hoverBorderColor : "transparent")
                border.width: picked ? Style.space(3) : Style.space(1)
                clip: true

                Image {
                  anchors.fill: parent
                  anchors.margins: tileItem.border.width
                  source: tileItem.modelData.thumb
                  fillMode: Image.PreserveAspectCrop
                  asynchronous: true
                  cache: false
                  sourceSize.width: card.tile * 2
                  sourceSize.height: card.tile * 2
                }

                Rectangle {
                  x: Style.space(6)
                  y: Style.space(6)
                  width: Math.max(number.implicitWidth + Style.space(12), height)
                  height: Style.space(26)
                  radius: height / 2
                  color: tileItem.picked ? Commons.Color.accent : Commons.Color.popups.background
                  border.color: Commons.Color.popups.border
                  border.width: 1
                  Text {
                    id: number
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: Commons.I18n.formatNumber(tileItem.modelData.n)
                    color: tileItem.picked ? Commons.Color.popups.background : Commons.Color.popups.text
                    font.family: Style.font.family
                    font.pixelSize: Style.font.subtitle
                    font.bold: true
                  }
                }

                Rectangle {
                  anchors.left: parent.left
                  anchors.right: parent.right
                  anchors.bottom: parent.bottom
                  anchors.margins: tileItem.border.width
                  height: caption.implicitHeight + Style.space(6)
                  color: Util.alpha(Commons.Color.popups.background, 0.8)
                  visible: tileArea.containsMouse && tileItem.modelData.source !== ""
                  Text {
                    id: caption
                    anchors.fill: parent
                    anchors.margins: Style.space(3)
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    text: tileItem.modelData.source
                    color: Commons.Color.popups.text
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                  }
                }

                MouseArea {
                  id: tileArea
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.toggle(tileItem.modelData.n)
                }
              }
            }
          }
        }
      }
    }
  }
}
