"""Annonces VoiceOver (macOS) ; sans effet ailleurs."""
from __future__ import annotations


def announce(text: str) -> None:
    try:
        from AppKit import (NSAccessibilityAnnouncementKey, NSAccessibilityAnnouncementRequestedNotification,
                            NSAccessibilityPriorityKey, NSAccessibilityPostNotificationWithUserInfo, NSApp)
        app = NSApp()
        if app is None:
            return
        NSAccessibilityPostNotificationWithUserInfo(
            app, NSAccessibilityAnnouncementRequestedNotification,
            {NSAccessibilityAnnouncementKey: text, NSAccessibilityPriorityKey: 90})   # 90 = NSAccessibilityPriorityHigh
    except Exception:  # noqa: BLE001 - hors macOS, pyobjc absent, offscreen : aucune annonce
        pass
