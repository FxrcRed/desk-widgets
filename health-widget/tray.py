import threading
from PIL import Image, ImageDraw
import pystray


def create_health_tray_icon(size=64):
    """Draw a liquid-glass rounded icon with an Apple-green vitality ring & pulse."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 4
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=16,
        fill=(18, 26, 36, 238),
        outline=(255, 255, 255, 132),
        width=2,
    )
    draw.rounded_rectangle(
        [pad + 3, pad + 3, size - pad - 3, size // 2],
        radius=12,
        fill=(255, 255, 255, 26),
    )

    draw.ellipse([14, 14, 50, 50], outline=(48, 209, 88, 255), width=5)
    draw.ellipse([23, 23, 41, 41], outline=(100, 210, 255, 255), width=4)
    return img


class WidgetTray:
    def __init__(self, controller):
        self.controller = controller
        self.icon = None
        self._thread = None

    def _en(self) -> bool:
        return self.controller.config.get("language", "en") == "en"

    def _t(self, zh: str, en: str) -> str:
        return en if self._en() else zh

    def _build_menu(self):
        c = self.controller
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: self._t("刷新表格与壁纸", "Refresh Plan & Wallpaper"),
                lambda icon, item: c.refresh_async(force_wallpaper=True),
                default=True,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: (
                    self._t("收起为紧凑模式", "Collapse to Compact")
                    if c.mode == "expanded"
                    else self._t("展开详细视图", "Expand Detailed View")
                ),
                lambda icon, item: c.toggle_mode(),
            ),
            pystray.MenuItem(
                lambda item: self._t(
                    f"久坐起身提醒（{c.config.get('work_minutes', 40)}分 → {c.config.get('break_minutes', 5)}分）",
                    f"Stand-Up Reminder ({c.config.get('work_minutes', 40)}m -> {c.config.get('break_minutes', 5)}m)",
                ),
                pystray.Menu(
                    pystray.MenuItem(
                        lambda item: self._t("开启久坐提醒", "Enable Stand-Up Reminder"),
                        lambda icon, item: c.toggle_reminder_enabled(),
                        checked=lambda item: bool(c.config.get("reminder_enabled", True)),
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("提醒音效", "Reminder Sounds"),
                        lambda icon, item: c.toggle_audio("sound_enabled"),
                        checked=lambda item: c.config.get("sound_enabled"),
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("休息音乐", "Break Music"),
                        lambda icon, item: c.toggle_audio("bgm_enabled"),
                        checked=lambda item: c.config.get("bgm_enabled"),
                    ),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem(
                        lambda item: (
                            self._t("提醒已暂停", "Reminders Paused")
                            if not c.config.get("reminder_enabled")
                            else self._t("坐回来 · 开始下一轮计时", "Back at Desk · Start Next")
                            if c.tracker.phase == "break_done"
                            else self._t(
                                f"立即站起来休息 {c.config.get('break_minutes', 5)} 分钟",
                                f"Start {c.config.get('break_minutes', 5)}m Break Now",
                            )
                        ),
                        lambda icon, item: (
                            c.tracker.start_next_session()
                            if c.tracker.phase == "break_done"
                            else c.tracker.start_break_now()
                        ),
                        enabled=lambda item: c.config.get("reminder_enabled") and c.tracker.phase != "resting",
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("弹出提醒条预览（不影响计时）", "Preview Break Popup"),
                        lambda icon, item: c.tracker.preview_reminder(),
                    ),
                    pystray.MenuItem(
                        lambda item: self._t(
                            f"延后 {c.config.get('snooze_minutes', 10)} 分钟",
                            f"Snooze {c.config.get('snooze_minutes', 10)}m",
                        ),
                        lambda icon, item: c.tracker.snooze(),
                        enabled=lambda item: c.tracker.phase in ("reminding", "resting", "snoozed"),
                    ),
                    pystray.MenuItem(
                        lambda item: (
                            self._t("跳过休息 · 直接下一轮", "Skip Break · Start Next")
                            if c.tracker.phase in ("reminding", "resting", "snoozed")
                            else self._t("重置连续用电脑计时", "Reset Work Timer")
                        ),
                        lambda icon, item: c.tracker.skip_or_reset(),
                    ),
                ),
            ),
            pystray.MenuItem(
                lambda item: self._t("隐私遮罩（仅展开模式可解锁）", "Privacy Mask (Unlock in Expanded)"),
                lambda icon, item: c.toggle_privacy_mask(),
                checked=lambda item: c._get_privacy_mask(),
                enabled=lambda item: c.mode == "expanded",
            ),
            pystray.MenuItem(
                lambda item: self._t("玻璃主题", "Glass Theme"),
                pystray.Menu(
                    pystray.MenuItem(
                        lambda item: self._t("深色玻璃", "Dark Glass"),
                        lambda icon, item: c.set_glass_theme("dark"),
                        checked=lambda item: c.config.get("glass_theme") == "dark",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("浅色玻璃", "Light Glass"),
                        lambda icon, item: c.set_glass_theme("light"),
                        checked=lambda item: c.config.get("glass_theme") == "light",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("清透水滴", "Clear"),
                        lambda icon, item: c.set_glass_theme("clear"),
                        checked=lambda item: c.config.get("glass_theme") == "clear",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        lambda item: self._t("跟随系统", "Follow System"),
                        lambda icon, item: c.set_glass_theme("auto"),
                        checked=lambda item: c.config.get("glass_theme") == "auto",
                        radio=True,
                    ),
                ),
            ),
            pystray.MenuItem(
                "Language / 语言",
                pystray.Menu(
                    pystray.MenuItem(
                        "中文",
                        lambda icon, item: c.set_language("zh"),
                        checked=lambda item: c.config.get("language", "en") == "zh",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        "English",
                        lambda icon, item: c.set_language("en"),
                        checked=lambda item: c.config.get("language", "en") == "en",
                        radio=True,
                    ),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: self._t("打开 Excel 原表", "Open Excel Workbook"),
                lambda icon, item: threading.Thread(
                    target=c.open_excel, daemon=True, name="OpenExcelThread"
                ).start(),
            ),
            pystray.MenuItem(
                lambda item: self._t("打开数据文件夹", "Open Data Folder"),
                lambda icon, item: threading.Thread(
                    target=c.open_data_folder, daemon=True, name="OpenFolderThread"
                ).start(),
            ),
            pystray.MenuItem(
                lambda item: self._t("重置位置与尺寸", "Reset Position & Size"),
                lambda icon, item: c.reset_geometry(),
            ),
            pystray.MenuItem(
                lambda item: self._t("开机自动启动", "Launch at Startup"),
                lambda icon, item: c.toggle_autostart(),
                checked=lambda item: c.is_autostart_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: self._t("退出小组件", "Quit Widget"),
                lambda icon, item: threading.Thread(
                    target=c.quit_app, daemon=True, name="QuitAppThread"
                ).start(),
            ),
        )

    def start(self):
        self.icon = pystray.Icon(
            "health_glass_widget",
            create_health_tray_icon(64),
            "Daily Health Widget",
            menu=self._build_menu(),
        )
        self._thread = threading.Thread(target=self.icon.run, daemon=True, name="TrayThread")
        self._thread.start()

    def update_menu(self):
        if self.icon:
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
