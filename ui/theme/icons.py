"""Icônes SVG vectorielles maison, monochromes, recolorées selon le thème (rendu HiDPI)."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui.theme.tokens import Tokens

_F = 'fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'
_FOLDER = '<path d="M3 7.5a1.5 1.5 0 0 1 1.5-1.5H9l2 2.2h8.5A1.5 1.5 0 0 1 21 9.7v8.8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/>'
SHAPES: dict[str, str] = {
    "folder": _FOLDER,
    "folder-open": '<path d="M3 18.5V6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.2h7a1.5 1.5 0 0 1 1.5 1.5V11"/>'
                   '<path d="M3 18.5l2.4-7a1.5 1.5 0 0 1 1.4-1h13.6a1 1 0 0 1 1 1.3l-2 6.2a1.5 1.5 0 0 1-1.4 1H4.5A1.5 1.5 0 0 1 3 18.5z"/>',
    "folder-plus": _FOLDER + '<path d="M12 11.5v5M9.5 14h5"/>',
    "folder-minus": _FOLDER + '<path d="M9.5 14h5"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.3-4.2L4 8.5"/><path d="M4 4v4.5h4.5"/>'
               '<path d="M4 13a8 8 0 0 0 14.3 4.2L20 15.5"/><path d="M20 20v-4.5h-4.5"/>',
    "zoom-out": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21M7.5 10.5h6"/>',
    "zoom-in": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21M7.5 10.5h6M10.5 7.5v6"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="2"/>'
                '<path d="M6.5 10h1M10.5 10h1M14.5 10h1M6.5 14h11"/>',
    "usb": '<path d="M12 3v14"/><path d="M9.5 5.5L12 3l2.5 2.5"/><circle cx="12" cy="19" r="2"/>'
           '<path d="M12 12l5-3v-2"/><rect x="15.5" y="4.5" width="3" height="2.5" rx=".5"/>'
           '<path d="M12 14.5l-4-2.5v-2"/><circle cx="8" cy="8.7" r="1.3"/>',
    "machine": '<path d="M3.5 19.5h17"/><path d="M5.5 19.5V9A2.5 2.5 0 0 1 8 6.5h10.5V11H15v8.5"/>'
               '<path d="M9 6.5V4.5h3v2M16.5 11v4"/><circle cx="9.5" cy="14" r="2"/>',
    "pdf": '<path d="M6 3h8l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/><path d="M14 3v5h5"/>'
           '<path d="M8.5 17v-4h1.6a1.2 1.2 0 0 1 0 2.4H8.5M13 17v-4M13 13h2M13 15h1.6"/>',
    "printer": '<path d="M7 9V3.5h10V9"/><rect x="3.5" y="9" width="17" height="8" rx="1.5"/>'
               '<path d="M7 14h10v6.5H7z"/>',
    "tags": '<path d="M3.5 4.5V11l8.8 8.8a1.5 1.5 0 0 0 2.1 0l5.4-5.4a1.5 1.5 0 0 0 0-2.1L11 3.5H4.5a1 1 0 0 0-1 1z"/>'
            '<circle cx="8" cy="8" r="1.4"/>',
    "bookmark": '<path d="M6 3h12v18l-6-4-6 4z"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.3a4.3 4.3 0 0 1 7.5 2.5C19.5 15.4 12 20 12 20z"/>',
    "note": '<path d="M5 5h14a1.5 1.5 0 0 1 1.5 1.5v8.5a1.5 1.5 0 0 1-1.5 1.5h-8.5L6 20v-3.5H5A1.5 1.5 0 0 1 3.5 15V6.5'
            'A1.5 1.5 0 0 1 5 5z"/><path d="M8 9.5h8M8 12.5h5"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
    "compass": '<circle cx="12" cy="12" r="8.5"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "trash": '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l.8 12.5h9.4L17.5 7M10 11v5M14 11v5"/>',
    "palette": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.4 0 1.9-1 1.4-2-.6-1.2.2-2.3 1.6-2.3h2a3.5 3.5 0 0 0 3.5-3.5C20.5 7 16.7 3.5 12 3.5z"/>'
               '<circle cx="8" cy="11" r="1.1"/><circle cx="11" cy="7.5" r="1.1"/><circle cx="15.5" cy="8.5" r="1.1"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.700 0 0 0 .34 1.870l.06.06a2 2 0 1 1-2.830 2.830l-.06-.06a1.700 1.700 0 0 0-2.880 1.200V21a2 2 0 0 1-4 0v-.09A1.700 1.700 0 0 0 7.100 19.700l-.06.06a2 2 0 1 1-2.830-2.830l.06-.06A1.700 1.700 0 0 0 3.090 14H3a2 2 0 0 1 0-4h.09A1.700 1.700 0 0 0 4.300 7.100l-.06-.06a2 2 0 1 1 2.830-2.830l.06.06A1.700 1.700 0 0 0 10 3.090V3a2 2 0 0 1 4 0v.09a1.700 1.700 0 0 0 2.900 1.200l.06-.06a2 2 0 1 1 2.830 2.830l-.06.06A1.700 1.700 0 0 0 20.910 10H21a2 2 0 0 1 0 4h-.09a1.700 1.700 0 0 0-1.510 1z"/>',
    "sidebar-left-open": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M9.5 5v14"/><path d="M5.500 8h2M5.500 11h2M5.500 14h2"/>',
    "sidebar-left-closed": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M9.5 5v14M13 9.500l2.500 2.500-2.500 2.500"/>',
    "sidebar-right-open": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M14.5 5v14"/><path d="M16.500 8h2M16.500 11h2M16.500 14h2"/>',
    "sidebar-right-closed": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M14.5 5v14M11 9.500L8.500 12l2.500 2.500"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-up": '<path d="M6 15l6-6 6 6"/>',
    "rows": '<rect x="3.5" y="5" width="17" height="5.500" rx="1.500"/><rect x="3.5" y="13.500" width="17" height="5.500" rx="1.500"/>',
    "sort": '<path d="M7 5v14M4 16l3 3 3-3M17 19V5M14 8l3-3 3 3"/>',
    "list": '<path d="M9 6.5h10.5M9 12h10.5M9 17.5h10.5M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
    "more": '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
    "pin": '<path d="M9 4h6l-1 5.2 3 3.3V14H7v-1.5l3-3.3z"/><path d="M12 14v6"/>',
    "tag-off": '<path d="M3.5 4.5V11l8.8 8.8a1.5 1.5 0 0 0 2.1 0l5.4-5.4a1.5 1.5 0 0 0 0-2.1L11 3.5H4.5a1 1 0 0 0-1 1z"/><path d="M4 4l16 16"/>',
    "image-off": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 17l5-5 4 4 3-3 5 5M4 4l16 16"/>',
    "alert": '<path d="M10.3 4.6L2.9 17.6a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.6a2 2 0 0 0-3.4 0z"/>'
             '<path d="M12 9.5v4M12 17v.2"/>',
    "convert": '<path d="M4 8h14l-3.5-3.5M20 16H6l3.5 3.5"/>',
    "fix": '<rect x="3.5" y="5" width="17" height="14" rx="2" stroke-dasharray="2.500 2"/><path d="M8 15.500l8-7M12.500 8.500H16v3.500"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/>',
    "moon": '<path d="M19.5 14.2A8 8 0 0 1 9.8 4.5a8 8 0 1 0 9.7 9.7z"/>',
    "auto": '<circle cx="12" cy="12" r="8"/><path d="M12 4v16M12 7.5l5.2 0M12 12h8M12 16.5h5.2"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    "sidebar-left": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M9.5 5v14"/>',
    "sidebar-right": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M14.5 5v14"/>',
    "clock": '<circle cx="12" cy="12" r="8"/><path d="M12 7.5V12l3 2"/>',
    "grid": '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/>'
            '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
    "reveal": '<path d="M14 5h5v5M19 5l-8 8"/><path d="M19 14v4a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 18V7a1.5 1.5 0 0 1 1.5-1.5H10"/>',
    "activity": '<path d="M3.5 12h4l2.5-6 4 12 2.5-6h4"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3A4 4 0 0 0 11 18.700l1-1"/>',
    "info": '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8v.2"/>',
    "eye": '<path d="M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/><circle cx="12" cy="12" r="3"/>',
    "library": '<rect x="3" y="4.5" width="4" height="15" rx="1"/><rect x="9" y="4.5" width="4" height="15" rx="1"/>'
               '<path d="M15.5 8l3.5-1 3 11-3.5 1z"/>',
    "star": '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 17l-5.2 2.7 1-5.9L3.5 9.7l5.9-.8z"/>',
    "flower": '<circle cx="12" cy="12" r="2.2"/><path d="M12 9.8c-2.5-2.5-2-5.8 0-6.3 2 .5 2.5 3.8 0 6.3zM14.2 12c2.5-2.5 5.8-2 6.3 0-.5 2-3.8 2.5-6.3 0z'
              'M12 14.2c2.5 2.5 2 5.8 0 6.3-2-.5-2.5-3.8 0-6.3zM9.8 12c-2.5 2.5-5.8 2-6.3 0 .5-2 3.8-2.5 6.3 0z"/>',
    "import": '<path d="M12 4v10M7.5 10l4.5 4.5 4.5-4.5"/><path d="M4.5 15v3a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3"/>',
    "export": '<path d="M12 14.5v-10M7.5 8.500L12 4l4.500 4.500"/><path d="M4.500 15v3a1.500 1.500 0 0 0 1.500 1.500h12a1.500 1.500 0 0 0 1.500-1.500v-3"/>',
    "spool": '<rect x="7.5" y="4.5" width="9" height="15" rx="1"/><path d="M5.5 4.5h13M5.5 19.5h13M7.5 9l9 2M7.5 13l9 2"/>',
    "sparkle": '<path d="M12 3.5l1.9 6.6 6.6 1.9-6.6 1.9L12 20.5l-1.9-6.6L3.5 12l6.6-1.9z"/>',
    "rotate-right": '<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20.5 3.5v4h-4"/>',
    "rotate-left": '<path d="M4 12a8 8 0 1 0 2.34-5.66"/><path d="M3.5 3.5v4h4"/>',
    "wand": '<path d="M4 20l9.5-9.5"/><path d="M16.5 3.5l1 2.5 2.5 1-2.5 1-1 2.5-1-2.5-2.5-1 2.5-1z"/>'
            '<path d="M19.5 14.5v3M18 16h3"/>',
    "nuancier": '<g transform="rotate(-30 12 20.5)"><rect x="9.8" y="4.5" width="4.4" height="16" rx="1.4"/></g>'
                '<g transform="rotate(30 12 20.5)"><rect x="9.8" y="4.5" width="4.4" height="16" rx="1.4"/></g>'
                '<rect x="9.8" y="3.5" width="4.4" height="17" rx="1.4"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/>'
            '<path d="M15.5 8.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.5a2 2 0 0 0 2 2h2.5"/>',
    "tool-select": '<path d="M6 3.5l12 7.5-5.200 1.300L10.500 18z"/>',
    "tool-nodes": '<path d="M5 18l5-9 4 5 5-8"/><rect x="3.500" y="16.500" width="3" height="3"/><rect x="8.500" y="7.500" width="3" height="3"/>'
                  '<rect x="12.500" y="12.500" width="3" height="3"/><rect x="17.500" y="4.500" width="3" height="3"/>',
    "tool-hand": '<path d="M8 12V6.500a1.500 1.500 0 0 1 3 0V11M11 10V5a1.500 1.500 0 0 1 3 0v6M14 10V6.500a1.500 1.500 0 0 1 3 0V14'
                 'a6 6 0 0 1-6 6h-.5a5 5 0 0 1-4-2L4 13.500a1.500 1.500 0 0 1 2.400-1.800L8 14"/>',
    "tool-measure": '<path d="M3.500 16.500l13-13 4 4-13 13z"/><path d="M7 13l2 2M10 10l1.500 1.500M13 7l2 2"/>',
    "pipette": '<path d="M16 4.500l3.500 3.500-2.500 2.500-3.500-3.500z"/><path d="M13.500 7l3.500 3.500L9 18.500l-3.500.5.500-3.500z"/>',
    "tool-rotate": '<path d="M20 12a8 8 0 1 1-2.500-5.800"/><path d="M20 4v4.500h-4.500"/>',
    "tool-rect": '<rect x="4" y="6" width="16" height="12" rx="1.500"/>',
    "tool-ellipse": '<ellipse cx="12" cy="12" rx="8.500" ry="6.500"/>',
    "tool-polygon": '<path d="M12 3.500l7.500 5.500-2.900 8.800H7.400L4.500 9z"/>',
    "tool-star": '<path d="M12 3.500l2.600 5.500 5.900.8-4.300 4.100 1.100 5.900L12 16.900 6.700 19.800l1.100-5.900L3.500 9.800l5.900-.8z"/>',
    "tool-line": '<path d="M5 19L19 5"/>',
    "zoom-fit": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/><rect x="9" y="9" width="6" height="6"/>',
    "tool-text": '<path d="M5 6.500V5h14v1.500M12 5v14M9.500 19h5"/>',
    "mail": '<rect x="3" y="5.500" width="18" height="13" rx="2"/><path d="M3.500 7l8.500 6 8.500-6"/>',
    "airdrop": '<circle cx="12" cy="12" r="1.500"/><path d="M8.500 15.500a5 5 0 1 1 7 0M5.600 18.400a9 9 0 1 1 12.800 0"/>',
    "send": '<path d="M21 3L3 10.500l7 3 3 7z"/><path d="M10 13.500L21 3"/>',
    "play": '<path d="M8 5l11 7-11 7z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.500"/>',
    "skip-prev": '<path d="M6 5v14M19 5l-10 7 10 7z"/>',
    "skip-next": '<path d="M18 5v14M5 5l10 7-10 7z"/>',
    "stitch-fill": '<rect x="4" y="5" width="16" height="14" rx="2"/><path d="M7.5 9h9M7.5 12h9M7.5 15h9"/>',
    "stitch-satin": '<path d="M4 7.500h16M4 16.500h16M6 7.500l2 9M10 7.500l2 9M14 7.500l2 9M18 7.500l.5 9"/>',
    "stitch-run": '<path d="M3.500 12h4M10 12h4M16.500 12h4"/>',
    "stitch-contour": '<circle cx="12" cy="12" r="7.500" stroke-dasharray="3 2.500"/>',
    "stitch-blanket": '<path d="M4 17h16M6.500 17v-7M11 17v-7M15.500 17v-7M20 17v-7"/>',
    "stitch-applique": '<rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="12" cy="12" r="3.500"/>',
    "stitch-meander": '<path d="M4 7h13a3 3 0 0 1 0 5H7a3 3 0 0 0 0 5h13"/>',
    "stitch-ripple": '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7.500"/>',
    "stitch-cross": '<path d="M4.500 5l5 5M9.500 5l-5 5M14.500 14l5 5M19.500 14l-5 5M14.500 5l5 5M19.500 5l-5 5M4.500 14l5 5M9.500 14l-5 5"/>',
    "stitch-tartan": '<path d="M4 8h16M4 16h16M8 4v16M16 4v16"/>',
    "bucket": '<path d="M19 11l-8-8-8.600 8.600a2 2 0 0 0 0 2.800l5.200 5.200a2 2 0 0 0 2.800 0z"/><path d="M5 2l5 5M2 13h15"/><path d="M22 20a2 2 0 1 1-4 0c0-1.600 1.700-2.400 2-4 .300 1.600 2 2.400 2 4z"/>',
    "stitch-motif": '<path d="M4 9c1.300-2 2.700-2 4 0s2.700 2 4 0 2.700-2 4 0 2.700 2 4 0M4 15c1.300-2 2.700-2 4 0s2.700 2 4 0 2.700-2 4 0 2.700 2 4 0"/>',
    "stitch-points": '<path d="M4.500 17h.01M9.500 11.500h.01M14.500 15h.01M19.500 8h.01"/>',
    "eye-off": '<path d="M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/><path d="M4 4l16 16"/>',
    "lock": '<rect x="5.500" y="10.500" width="13" height="9" rx="2"/><path d="M8.500 10.500V8a3.500 3.500 0 0 1 7 0v2.500"/>',
    "scissors": '<circle cx="6.500" cy="7" r="2.500"/><circle cx="6.500" cy="17" r="2.500"/><path d="M8.500 8.500L20 18M8.500 15.500L20 6"/>',
    "arrow-up": '<path d="M12 19V5M6.500 10.500L12 5l5.500 5.500"/>',
    "arrow-down": '<path d="M12 5v14M6.500 13.500L12 19l5.500-5.500"/>',
    "flip-h": '<path d="M12 4v16"/><path d="M9 7L4 17h5zM15 7l5 10h-5z"/>',
    "site-add": '<path d="M20.500 12.500A9 9 0 1 1 11.500 3"/><path d="M3 12h17M11.500 3c-2.500 2.500-3.500 5.500-3.500 9s1 6.500 3.500 9M11.500 3c1 1 1.800 2.200 2.300 3.500"/><path d="M18 2.500v6M15 5.500h6"/>',
    "flip-v": '<path d="M4 12h16M7 9.500l5-5 5 5zM7 14.500l5 5 5-5z"/>',
}
SHAPES["warning"] = SHAPES["alert"]       # un seul triangle d'alerte dans toute l'app
BOOKMARK_YELLOW = "#F2B705"               # bookmark plein, thème sombre (7,6:1) ; t.warning est brun en thème clair
BOOKMARK_GOLD_DAY = "#B88600"             # thème clair : 3,3:1 sur blanc (le jaune vif ne fait que 1,8:1)
FILLED = {"heart-fill": "heart", "bookmark-fill": "bookmark"}


def svg_for(name: str, color: str, fill: bool = False) -> bytes:
    shape = SHAPES[FILLED.get(name, name)]
    fill_attr = f' fill="{color}"' if (fill or name in FILLED) else ""
    attrs = _F.format(c=color)
    if fill_attr:
        attrs = attrs.replace('fill="none"', fill_attr.strip())
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g {attrs}>{shape}</g></svg>'
            ).encode()


def pixmap(name: str, color: str, size: int = 20, dpr: float | None = None) -> QPixmap:
    if dpr is None:
        scr = QGuiApplication.primaryScreen()
        dpr = scr.devicePixelRatio() if scr else 1.0
    px = QPixmap(round(size * dpr), round(size * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg_for(name, color))).render(p, QRectF(0, 0, px.width(), px.height()))
    p.end()
    px.setDevicePixelRatio(dpr)
    return px


def icon(name: str, t: Tokens, size: int = 20, accent: bool = False) -> QIcon:
    """Icône aux états Normal / Désactivé / Actif recolorés selon les jetons du thème."""
    ic = QIcon()
    main = t.accent if accent else t.text
    ic.addPixmap(pixmap(name, main, size), QIcon.Mode.Normal)
    ic.addPixmap(pixmap(name, t.disabled, size), QIcon.Mode.Disabled)
    ic.addPixmap(pixmap(name, main, size), QIcon.Mode.Active)
    ic.addPixmap(pixmap(name, t.accent, size), QIcon.Mode.Selected)
    return ic


def image(name: str, color: str, size: int) -> QImage:
    return pixmap(name, color, size, 1.0).toImage()
