pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "World.js" as World

// The home's map (DESIGN.md "地图"): Natural Earth land drawn locally, the exit's glowing mark,
// grey dots for the regions with nodes and faint ones for the other regions the app knows. It
// can be dragged, sideways round the world and up and down no further than the land; five
// seconds after the last drag it glides back to the exit in 0.7s, at once while the system
// reduces motion. Hovering a dot names it.
Item {
    id: root

    // Where the map rests: the exit, or the region the next connection would use.
    property real homeLon: 105
    property real homeLat: 30
    property bool markVisible: false
    property color markColor: Theme.success
    // [{code, label, lon, lat}]: the regions with nodes, and the other regions the app knows.
    property var places: []
    property var spots: []
    // Pixels for each degree of longitude, and where the resting point sits in the box.
    property real degree: 7.5
    property real anchorX: 0.45
    property real anchorY: 0.49

    property real centerLon: homeLon
    property real centerLat: homeLat
    property real glide: 0  // 0 → 1 while gliding back
    property real glideFromLon
    property real glideToLon
    property real glideFromLat

    readonly property real originX: width * anchorX - centerLon * degree
    readonly property real originY: height * anchorY + mercator(centerLat) * degree
    // The label of the dot under the pointer, and where it is.
    property string hoverLabel
    property point hoverAt

    function mercator(lat: real): real {
        const clamped = Math.max(-80, Math.min(84, lat))
        return Math.log(Math.tan(Math.PI / 4 + clamped * Math.PI / 360)) * 180 / Math.PI
    }

    function latitude(y: real): real {
        return Math.atan(Math.sinh(y * Math.PI / 180)) * 180 / Math.PI
    }

    // A place on the copy of the world nearest the centre, so the Pacific joins up.
    function pointOf(lon: real, lat: real): point {
        const wrapped = lon + 360 * Math.round((centerLon - lon) / 360)
        return Qt.point(originX + wrapped * degree, originY - mercator(lat) * degree)
    }

    function rest() {
        glider.stop()
        centerLon = Qt.binding(() => root.homeLon)
        centerLat = Qt.binding(() => root.homeLat)
    }

    function goHome() {
        idle.stop()
        if (centerLon === homeLon && centerLat === homeLat) {
            rest()
            return
        }
        if (Motion.reduced) {
            rest()
            return
        }
        // The short way round: a long drag may leave the centre a world away.
        glideFromLon = centerLon
        glideToLon = homeLon + 360 * Math.round((centerLon - homeLon) / 360)
        glideFromLat = centerLat
        glider.restart()
    }

    clip: true
    onGlideChanged: {
        if (!glider.running)
            return
        centerLon = glideFromLon + (glideToLon - glideFromLon) * glide
        centerLat = glideFromLat + (homeLat - glideFromLat) * glide
    }

    component Dot: Rectangle {
        id: dot

        required property var modelData
        readonly property point at: root.pointOf(modelData.lon, modelData.lat)
        property real size: 8

        objectName: "mapDot"
        x: at.x - width / 2
        y: at.y - height / 2
        width: size
        height: size
        radius: size / 2
        visible: at.x > -8 && at.y > -8 && at.x < root.width + 8 && at.y < root.height + 8

        // A wider ring than the dot names it on hover.
        HoverHandler {
            margin: 10 - dot.size / 2
            onHoveredChanged: {
                if (hovered) {
                    root.hoverLabel = dot.modelData.label
                    root.hoverAt = Qt.binding(() => dot.at)
                } else if (root.hoverLabel === dot.modelData.label) {
                    root.hoverLabel = ""
                }
            }
        }
    }

    // The map's ground, land, dots and mark: what the label's glass blurs.
    Rectangle {
        id: scene

        anchors.fill: parent
        color: Theme.background

        Item {
            x: root.originX
            y: root.originY
            scale: root.degree / 10
            transformOrigin: Item.TopLeft

            Repeater {
                model: [-3600, 0, 3600]

                // Made again after the window gives its graphics back (Graphics.qml).
                Loader {
                    required property int modelData

                    x: modelData
                    active: Graphics.shapes

                    // The curve renderer takes some 13 seconds a copy to fill this outline, on the
                    // GUI thread, so the window would answer nothing, not even a request to quit.
                    // The geometry renderer fills it; the smooth coastline covers its jagged edge.
                    sourceComponent: Item {
                        Shape {
                            preferredRendererType: Shape.GeometryRenderer

                            ShapePath {
                                fillColor: Theme.mapLand
                                strokeColor: "transparent"

                                PathSvg {
                                    path: World.land()
                                }
                            }
                        }

                        Shape {
                            preferredRendererType: Shape.CurveRenderer

                            ShapePath {
                                fillColor: "transparent"
                                strokeColor: Theme.mapLandLine
                                strokeWidth: 8 / root.degree
                                joinStyle: ShapePath.RoundJoin

                                PathSvg {
                                    path: World.land()
                                }
                            }
                        }
                    }
                }
            }
        }

        Repeater {
            model: root.spots

            Dot {
                size: 5
                color: Qt.alpha(Theme.mapPlace, 0.45)
            }
        }

        Repeater {
            model: root.places

            Dot {
                size: 8
                color: Theme.mapPlace
                border.width: 1
                border.color: Qt.rgba(0, 0, 0, 0.35)
            }
        }

        Item {
            readonly property point at: root.pointOf(root.homeLon, root.homeLat)

            visible: root.markVisible
            x: at.x
            y: at.y

            Rectangle {
                anchors.centerIn: parent
                width: 28
                height: 28
                radius: 14
                color: Qt.alpha(root.markColor, 0.18)
            }

            Rectangle {
                anchors.centerIn: parent
                width: 11
                height: 11
                radius: 5.5
                color: root.markColor
                border.width: 2
                border.color: "#FFFFFF"
            }
        }
    }

    // The hovered dot's name, in a small glass label beside it.
    Item {
        visible: root.hoverLabel !== ""
        x: Math.min(root.hoverAt.x + 10, root.width - width - Theme.overlayMargin)
        y: root.hoverAt.y - height - 8
        width: label.implicitWidth + 16
        height: 24

        OverlayShadow {
            anchors.fill: parent
            radius: Theme.radiusSm
            blur: Theme.glassShadowBlur
            offsetY: Theme.glassShadowY
            color: Theme.shadowGlass
        }

        Glass {
            anchors.fill: parent
            backdrop: scene
            radius: Theme.radiusSm
        }

        UiText {
            id: label

            anchors.centerIn: parent
            text: root.hoverLabel
            role: Theme.type.labelSm
        }
    }

    DragHandler {
        id: drag

        property real startLon
        property real startLat

        target: null
        cursorShape: active ? Qt.ClosedHandCursor : Qt.ArrowCursor
        onActiveChanged: {
            if (active) {
                glider.stop()
                idle.stop()
                startLon = root.centerLon
                startLat = root.centerLat
            } else {
                idle.restart()
            }
        }
        onTranslationChanged: {
            if (!active)
                return
            const lon = startLon - translation.x / root.degree
            root.centerLon = ((lon + 180) % 360 + 360) % 360 - 180
            const y = root.mercator(startLat) + translation.y / root.degree
            root.centerLat = Math.max(-55, Math.min(70, root.latitude(y)))
        }
    }

    Timer {
        id: idle

        interval: 5000
        onTriggered: root.goHome()
    }

    NumberAnimation {
        id: glider

        target: root
        property: "glide"
        from: 0
        to: 1
        duration: 700
        easing.type: Easing.OutCubic
        onFinished: root.rest()
    }
}
