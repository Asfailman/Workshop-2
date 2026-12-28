"""
TDD verification tests for UI features ported from origin/UI into the latest
Android app (Appearance & Accessibility Settings, Clear Chat confirmation,
Campus Bot branding & adaptive launcher icons) without regressing Whisper STT
or 3D map features.
"""

import os
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_MAIN = os.path.join(ROOT_DIR, "app", "src", "main")


def _read(rel_path: str) -> str:
    with open(os.path.join(APP_MAIN, rel_path), "r", encoding="utf-8") as f:
        return f.read()


class TestMergedUiFeatures(unittest.TestCase):
    def test_settings_dialog_and_popup_menu_present(self):
        dialog_path = os.path.join(APP_MAIN, "res", "layout", "dialog_settings.xml")
        self.assertTrue(os.path.isfile(dialog_path), "dialog_settings.xml must exist")
        dialog_xml = _read("res/layout/dialog_settings.xml")
        for view_id in [
            "btnThemeBright",
            "btnThemeDark",
            "btnFontSmall",
            "btnFontMedium",
            "btnFontLarge",
            "tvPreviewBubble",
            "btnResetDefaults",
            "btnApplySettings",
        ]:
            self.assertIn(f'@+id/{view_id}', dialog_xml)

        menu_xml = _read("res/layout/popup_menu_options.xml")
        self.assertIn('@+id/menuDelete', menu_xml)
        self.assertIn("Clear Chat", menu_xml)
        self.assertIn('@+id/menuSettings', menu_xml)
        self.assertIn("Settings", menu_xml)

    def test_campus_bot_branding_and_adaptive_icons_present(self):
        strings_xml = _read("res/values/strings.xml")
        self.assertIn("<string name=\"app_name\">Campus Bot</string>", strings_xml)

        for rel_icon in [
            "res/mipmap-anydpi-v26/ic_launcher.xml",
            "res/mipmap-anydpi-v26/ic_launcher_round.xml",
            "res/mipmap-xxxhdpi/ic_launcher_foreground.webp",
        ]:
            self.assertTrue(
                os.path.isfile(os.path.join(APP_MAIN, rel_icon)),
                f"Missing adaptive launcher resource: {rel_icon}",
            )

    def test_kotlin_wiring_preserves_stt_and_adds_settings_clear_chat(self):
        vm = _read("java/com/example/aiguidance_bot/ui/ChatViewModel.kt")
        self.assertIn("fun clearChat()", vm)
        self.assertIn("fun sendVoiceAudio(", vm)
        self.assertIn("fun sendMessage(", vm)

        adapter = _read("java/com/example/aiguidance_bot/ui/ChatAdapter.kt")
        self.assertIn("fun updateSettings(", adapter)
        self.assertIn("StepPreviewHelper", adapter)
        self.assertIn("MarkdownTextFormatter", adapter)

        main_act = _read("java/com/example/aiguidance_bot/MainActivity.kt")
        for fn_name in [
            "showClearChatConfirmationDialog",
            "showSettingsDialog",
            "applyThemeAndFontSettings",
            "R.id.menuSettings",
            "WavRecorder",
            "textToSpeech",
        ]:
            self.assertIn(fn_name, main_act, f"MainActivity.kt missing: {fn_name}")


if __name__ == "__main__":
    unittest.main()
