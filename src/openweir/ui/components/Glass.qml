pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Effects

// The glass on the home's map (DESIGN.md "玻璃"): what `backdrop` draws under it, blurred and
// more saturated as CSS's backdrop-filter: blur(24px) saturate(1.6) draws it, under the glass
// tint, a 1px line inside and a 0.5px edge outside. It draws the part of the backdrop under it again only when the
// backdrop changes. Where Qt Quick draws without shaders, as the software renderer does, the
// tint shows the backdrop as it is; while the system reduces transparency the glass is
// `surface`.
Item {
    id: glass

    // Drawn under the glass, and held by the item that holds the glass or one holding that.
    property Item backdrop
    property real radius
    readonly property bool solid: Theme.appearance?.reducedTransparency ?? false
    readonly property bool blurs: backdrop !== null && !solid && GraphicsInfo.shaderType === GraphicsInfo.RhiShader
    // Where the glass lies on the backdrop; adding up the holders' places follows their moves.
    readonly property rect area: {
        let x = 0
        let y = 0
        for (let item = glass; item !== null && item !== backdrop?.parent; item = item.parent) {
            x += item.x
            y += item.y
        }
        return Qt.rect(x - (backdrop?.x ?? 0), y - (backdrop?.y ?? 0), width, height)
    }

    Loader {
        objectName: "glassBlur"
        anchors.fill: parent
        active: glass.blurs

        sourceComponent: Item {
            ShaderEffectSource {
                id: behind

                anchors.fill: parent
                visible: false
                sourceItem: glass.backdrop
                sourceRect: glass.area
                // Half the points: the blur leaves no detail finer than that.
                textureSize: Qt.size(Math.ceil(glass.width / 2), Math.ceil(glass.height / 2))
            }

            Rectangle {
                id: shape

                anchors.fill: parent
                visible: false
                layer.enabled: true
                radius: glass.radius
            }

            // blurMax 64 with blurMultiplier 0.3 blurs as a Gaussian of sigma 24 does, CSS's
            // blur(24px), measured at one and two pixels a point.
            MultiEffect {
                anchors.fill: parent
                source: behind
                autoPaddingEnabled: false
                blurEnabled: true
                blur: 1
                blurMax: 64
                blurMultiplier: 0.3
                saturation: 0.6
                maskEnabled: true
                maskSource: shape
            }
        }
    }

    Rectangle {
        objectName: "glassTint"
        anchors.fill: parent
        radius: glass.radius
        color: glass.solid ? Theme.surface : Theme.glass
        border.width: 1
        border.color: Theme.glassLine
    }

    Rectangle {
        objectName: "glassEdge"
        anchors.fill: parent
        anchors.margins: -0.5
        radius: glass.radius + 0.5
        color: "transparent"
        border.width: 0.5
        border.color: Theme.glassEdge
    }
}
