// GENERATED from DESIGN.md by scripts/gen_theme.py. Do not edit; edit DESIGN.md.

pragma Singleton
import QtQuick
import OpenWeir

QtObject {
    // Main.qml binds this to the injected Appearance; the theme is light without one.
    property Appearance appearance
    readonly property bool dark: appearance?.dark ?? false

    // ---- colors: dark ? colors.dark.<role> : colors.<role> ----
    readonly property color brand: dark ? "#365FF5" : "#365FF5"  // brand
    readonly property color primary: dark ? "#365FF5" : "#365FF5"  // primary
    readonly property color primaryHover: dark ? "#2449D8" : "#2449D8"  // primary-hover
    readonly property color primaryPressed: dark ? "#2449D8" : "#2449D8"  // primary-pressed
    readonly property color textOnPrimary: dark ? "#FFFFFF" : "#FFFFFF"  // on-primary
    readonly property color accent: dark ? "#51A2FF" : "#365FF5"  // accent
    readonly property color focus: dark ? "#51A2FF" : "#365FF5"  // focus
    readonly property color link: dark ? "#51A2FF" : "#193CB8"  // link
    readonly property color linkHover: dark ? "#51A2FF" : "#2449D8"  // link-hover
    readonly property color background: dark ? "#0E0F13" : "#F5F5F7"  // background
    readonly property color sidebar: dark ? "#16171C" : "#EAEAEF"  // sidebar
    readonly property color sidebarLine: dark ? "#14FFFFFF" : "#0F000000"  // sidebar-line
    readonly property color sidebarHover: dark ? "#202128" : "#E1E1E6"  // sidebar-hover
    readonly property color sidebarCurrent: dark ? "#2C2D32" : "#DCDCE0"  // sidebar-current
    readonly property color surface: dark ? "#17181D" : "#FFFFFF"  // surface
    readonly property color surfaceSubtle: dark ? "#202128" : "#EBEBED"  // surface-subtle
    readonly property color surfaceSelected: dark ? "#192739" : "#EBEFFE"  // surface-selected
    readonly property color menu: dark ? "#202128" : "#F6F6F8"  // menu
    readonly property color menuSelected: dark ? "#365FF5" : "#365FF5"  // menu-selected
    readonly property color controlTrack: dark ? "#26272F" : "#E4E4E6"  // control-track
    readonly property color controlThumb: dark ? "#3A3B45" : "#FFFFFF"  // control-thumb
    readonly property color tile: dark ? "#202128" : "#E9EBF0"  // tile
    readonly property color divider: dark ? "#2A2B30" : "#EBEBEB"  // divider
    readonly property color border: dark ? "#2A2B30" : "#EDEDED"  // border
    readonly property color borderButton: dark ? "#2A2B30" : "#DBDBDB"  // border-button
    readonly property color borderControl: dark ? "#2A2B30" : "#DBDBDB"  // border-control
    readonly property color badgeRing: dark ? "#1FFFFFFF" : "#E8E8E8"  // badge-ring
    readonly property color overlayLine: dark ? "#24FFFFFF" : "#1F000000"  // overlay-line
    readonly property color text: dark ? "#F2F3F5" : "#1D1D1F"  // text
    readonly property color textSecondary: dark ? "#A1A3AD" : "#5E5E63"  // text-secondary
    readonly property color textMuted: dark ? "#A1A3AD" : "#5E5E63"  // text-muted
    readonly property color textTertiary: dark ? "#8E919C" : "#86868B"  // text-tertiary
    readonly property color textOnMap: dark ? "#C4C6CE" : "#4A4A4F"  // text-on-map
    readonly property color textOnGlass: dark ? "#C4C6CE" : "#55555A"  // text-on-glass
    readonly property color searchPlaceholder: dark ? "#9A9CA6" : "#5E5E63"  // search-placeholder
    readonly property color success: dark ? "#00D492" : "#009966"  // success
    readonly property color successText: dark ? "#00D492" : "#00694A"  // success-text
    readonly property color successTint: dark ? "#2400D492" : "#E3F4EC"  // success-tint
    readonly property color warning: dark ? "#FFA22E" : "#FA8900"  // warning
    readonly property color warningDot: dark ? "#FDB022" : "#FDB022"  // warning-dot
    readonly property color warningText: dark ? "#FFB86A" : "#A34B07"  // warning-text
    readonly property color warningTint: dark ? "#29FA8900" : "#FFF1DF"  // warning-tint
    readonly property color danger: dark ? "#FB2C36" : "#E7000B"  // danger
    readonly property color dangerText: dark ? "#FF6467" : "#C10007"  // danger-text
    readonly property color dangerTint: dark ? "#29FB2C36" : "#FDE8E8"  // danger-tint
    readonly property color info: dark ? "#00A6F4" : "#00A6F4"  // info
    readonly property color infoText: dark ? "#74D4FF" : "#0069A8"  // info-text
    readonly property color infoTint: dark ? "#2900A6F4" : "#E2F4FD"  // info-tint
    readonly property color neutral: dark ? "#8E8E93" : "#8E8E93"  // neutral
    readonly property color neutralText: dark ? "#A4A4A4" : "#5D5D5D"  // neutral-text
    readonly property color neutralTint: dark ? "#2E8E8E93" : "#EFEFF1"  // neutral-tint
    readonly property color mapLand: dark ? "#25262D" : "#D2D6DF"  // map-land
    readonly property color mapLandLine: dark ? "#33343C" : "#FFFFFF"  // map-land-line
    readonly property color mapPlace: dark ? "#8E8E93" : "#8E8E93"  // map-place
    readonly property color glass: dark ? "#991C1C1E" : "#99FFFFFF"  // glass
    readonly property color glassFill: dark ? "#3D787880" : "#24787880"  // glass-fill
    readonly property color glassLine: dark ? "#1FFFFFFF" : "#0F000000"  // glass-line
    readonly property color glassEdge: dark ? "#1AFFFFFF" : "#14000000"  // glass-edge
    readonly property color chartUpload: dark ? "#F28A4B" : "#C2410C"  // chart-upload
    readonly property color scrim: dark ? "#8C000000" : "#610F1014"  // scrim
    readonly property color captionHover: dark ? "#0FFFFFFF" : "#0F000000"  // caption-hover
    readonly property color captionPressed: dark ? "#0AFFFFFF" : "#0A000000"  // caption-pressed
    readonly property color captionClose: dark ? "#C42B1C" : "#C42B1C"  // caption-close
    readonly property color shadowOverlay: dark ? "#73000000" : "#33000000"  // shadow-overlay
    readonly property color shadowGlass: dark ? "#80000000" : "#240F172A"  // shadow-glass
    readonly property color shadowSegment: dark ? "#1F000000" : "#1F000000"  // shadow-segment

    // ---- typography (fontSize px, fontWeight 100-900, lineHeight multiplier) ----
    component TypeRole: QtObject {
        property string fontFamily
        property int fontSize
        property int fontWeight
        property real lineHeight: 1.0
    }
    component TypeScale: QtObject {
        readonly property TypeRole display: TypeRole {  // display
            fontFamily: "Inter"
            fontSize: 26
            fontWeight: 600
            lineHeight: 1.23
        }
        readonly property TypeRole title: TypeRole {  // title
            fontFamily: "Inter"
            fontSize: 15
            fontWeight: 600
            lineHeight: 1.4
        }
        readonly property TypeRole headline: TypeRole {  // headline
            fontFamily: "Inter"
            fontSize: 14
            fontWeight: 600
            lineHeight: 1.36
        }
        readonly property TypeRole bodyMd: TypeRole {  // body-md
            fontFamily: "Inter"
            fontSize: 13
            fontWeight: 400
            lineHeight: 1.38
        }
        readonly property TypeRole bodyMdMedium: TypeRole {  // body-md-medium
            fontFamily: "Inter"
            fontSize: 13
            fontWeight: 500
            lineHeight: 1.38
        }
        readonly property TypeRole bodyMdStrong: TypeRole {  // body-md-strong
            fontFamily: "Inter"
            fontSize: 13
            fontWeight: 600
            lineHeight: 1.38
        }
        readonly property TypeRole bodySm: TypeRole {  // body-sm
            fontFamily: "Inter"
            fontSize: 12
            fontWeight: 400
            lineHeight: 1.42
        }
        readonly property TypeRole labelMd: TypeRole {  // label-md
            fontFamily: "Inter"
            fontSize: 13
            fontWeight: 500
            lineHeight: 1.2
        }
        readonly property TypeRole labelSm: TypeRole {  // label-sm
            fontFamily: "Inter"
            fontSize: 12
            fontWeight: 500
            lineHeight: 1.2
        }
        readonly property TypeRole labelSmStrong: TypeRole {  // label-sm-strong
            fontFamily: "Inter"
            fontSize: 12
            fontWeight: 600
            lineHeight: 1.2
        }
        readonly property TypeRole caption: TypeRole {  // caption
            fontFamily: "Inter"
            fontSize: 11
            fontWeight: 400
            lineHeight: 1.45
        }
        readonly property TypeRole sectionLabel: TypeRole {  // section-label
            fontFamily: "Inter"
            fontSize: 11
            fontWeight: 600
            lineHeight: 1.45
        }
        readonly property TypeRole labelXs: TypeRole {  // label-xs
            fontFamily: "Inter"
            fontSize: 11
            fontWeight: 500
            lineHeight: 1.2
        }
        readonly property TypeRole dataMd: TypeRole {  // data-md
            fontFamily: "JetBrains Mono"
            fontSize: 12
            fontWeight: 400
            lineHeight: 1.5
        }
        readonly property TypeRole dataSm: TypeRole {  // data-sm
            fontFamily: "JetBrains Mono"
            fontSize: 11
            fontWeight: 400
            lineHeight: 1.6
        }
    }
    readonly property TypeScale type: TypeScale {}

    // ---- rounded ----
    readonly property int radiusXs: 4  // rounded.xs
    readonly property int radiusSm: 6  // rounded.sm
    readonly property int radiusMd: 8  // rounded.md
    readonly property int radiusRow: 10  // rounded.row
    readonly property int radiusLg: 12  // rounded.lg
    readonly property int radiusXl: 14  // rounded.xl
    readonly property int radiusSheet: 20  // rounded.sheet
    readonly property int radiusAlert: 22  // rounded.alert
    readonly property int radiusFull: 9999  // rounded.full

    // ---- spacing ----
    readonly property int base: 4  // spacing.base
    readonly property int space1: 4  // spacing.1
    readonly property int space2: 8  // spacing.2
    readonly property int space3: 12  // spacing.3
    readonly property int space4: 16  // spacing.4
    readonly property int space5: 20  // spacing.5
    readonly property int space6: 24  // spacing.6
    readonly property int space8: 32  // spacing.8
    readonly property int space10: 40  // spacing.10
    readonly property int pageX: 20  // spacing.page-x
    readonly property int pageBottom: 20  // spacing.page-bottom
    readonly property int railWidth: 76  // spacing.rail-width
    readonly property int railMargin: 8  // spacing.rail-margin
    readonly property int railItemWidth: 62  // spacing.rail-item-width
    readonly property int serverPanelWidth: 360  // spacing.server-panel-width
    readonly property int serverPanelMinWidth: 300  // spacing.server-panel-min-width
    readonly property int mapMinWidth: 480  // spacing.map-min-width
    readonly property int connectionCardWidth: 440  // spacing.connection-card-width
    readonly property int usageCardWidth: 200  // spacing.usage-card-width
    readonly property int groupColumnMin: 400  // spacing.group-column-min
    readonly property int nameMinWidth: 160  // spacing.name-min-width
    readonly property int windowDefaultWidth: 1200  // spacing.window-default-width
    readonly property int windowDefaultHeight: 780  // spacing.window-default-height
    readonly property int windowMinWidth: 960  // spacing.window-min-width
    readonly property int windowMinHeight: 640  // spacing.window-min-height
    readonly property int titlebarHeight: 52  // spacing.titlebar-height
    readonly property int titlebarPageTop: 0  // spacing.titlebar-page-top
    readonly property int windowsTitlebarHeight: 48  // spacing.windows-titlebar-height
    readonly property int captionButtonWidth: 46  // spacing.caption-button-width
    readonly property int captionButtonHeight: 32  // spacing.caption-button-height
    readonly property int railTopMacos: 40  // spacing.rail-top-macos
    readonly property int railTopWindows: 14  // spacing.rail-top-windows
    readonly property int railTopLinux: 14  // spacing.rail-top-linux
    readonly property int railMark: 36  // spacing.rail-mark
    readonly property int controlSm: 22  // spacing.control-sm
    readonly property int controlMd: 28  // spacing.control-md
    readonly property int controlLg: 32  // spacing.control-lg
    readonly property int controlXl: 38  // spacing.control-xl
    readonly property int fieldHeight: 30  // spacing.field-height
    readonly property int chipHeight: 26  // spacing.chip-height
    readonly property int badgeHeight: 20  // spacing.badge-height
    readonly property int tileWidth: 28  // spacing.tile-width
    readonly property int tileHeight: 20  // spacing.tile-height
    readonly property int flagSize: 18  // spacing.flag-size
    readonly property int markSize: 35  // spacing.mark-size
    readonly property int settingsSelectWidth: 140  // spacing.settings-select-width
    readonly property int rowSingle: 40  // spacing.row-single
    readonly property int rowDouble: 48  // spacing.row-double
    readonly property int rowHeader: 32  // spacing.row-header
    readonly property int rowTable: 34  // spacing.row-table
    readonly property int overlayGap: 4  // spacing.overlay-gap
    readonly property int overlayMargin: 8  // spacing.overlay-margin
    readonly property int overlayShadowY: 12  // spacing.overlay-shadow-y
    readonly property int overlayShadowBlur: 36  // spacing.overlay-shadow-blur
    readonly property int glassShadowY: 8  // spacing.glass-shadow-y
    readonly property int glassShadowBlur: 28  // spacing.glass-shadow-blur
    readonly property int menuMinWidth: 180  // spacing.menu-min-width
    readonly property int menuMaxWidth: 480  // spacing.menu-max-width
    readonly property int menuItemHeight: 24  // spacing.menu-item-height
    readonly property int popoverMinWidth: 240  // spacing.popover-min-width
    readonly property int popoverMaxWidth: 360  // spacing.popover-max-width
    readonly property int dialogWidth: 368  // spacing.dialog-width
    readonly property int dialogWidthWide: 576  // spacing.dialog-width-wide
    readonly property int dialogWidthEditor: 840  // spacing.dialog-width-editor
    readonly property int alertWidth: 300  // spacing.alert-width
    readonly property int installerWidth: 640  // spacing.installer-width
    readonly property int installerHeight: 440  // spacing.installer-height
    readonly property int listHeaderHeight: 28  // spacing.list-header-height
    readonly property int insertionLine: 2  // spacing.insertion-line
    readonly property int editorMinHeight: 240  // spacing.editor-min-height
    readonly property int glowHeight: 300  // spacing.glow-height

    // ---- opacity ----
    readonly property real disabledOpacity: 0.4  // opacity.disabled
    readonly property real unsupportedOpacity: 0.45  // opacity.unsupported
    readonly property real glowOpacity: 0.28  // opacity.glow
}
