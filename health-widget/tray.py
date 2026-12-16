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

    def _build_menu(self):
        c = self.controller
        return pystray.Menu(
            pystray.MenuItem(
                "刷新表格与壁纸",
                lambda icon, item: c.refresh_async(force_wallpaper=True),
                default=True,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: "收起为紧凑模式" if c.config.get("mode") == "expanded" else "展开详细视图",
                lambda icon, item: c.toggle_mode(),
            ),
            pystray.MenuItem(
                lambda item: f"久坐起身提醒（{c.config.get('work_minutes', 40)}分 → {c.config.get('break_minutes', 5)}分）",
                pystray.Menu(
                    pystray.MenuItem(
                        "开启久坐提醒",
                        lambda icon, item: c.toggle_reminder_enabled(),
                        checked=lambda item: bool(c.config.get("reminder_enabled", True)),
                    ),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem(
                        lambda item: f"立即站起来休息 {c.config.get('break_minutes', 5)} 分钟",
                        lambda icon, item: c.tracker.start_break_now(),
                    ),
                    pystray.MenuItem(
                        "弹出提醒条预览（不影响计时）",
                        lambda icon, item: c.tracker.preview_reminder(),
                    ),
                    pystray.MenuItem(
                        lambda item: f"延后 {c.config.get('snooze_minutes', 10)} 分钟",
                        lambda icon, item: c.tracker.snooze(),
                        enabled=lambda item: c.tracker.phase in ("reminding", "resting", "snoozed"),
                    ),
                    pystray.MenuItem(
                        "重置连续用电脑计时",
                        lambda icon, item: c.tracker.skip_or_reset(),
                    ),
                ),
            ),
            pystray.MenuItem(
                "隐私遮罩（仅展开模式可解锁）",
                lambda icon, item: c.toggle_privacy_mask(),
                checked=lambda item: c._get_privacy_mask(),
                enabled=lambda item: c.config.get("mode") == "expanded",
            ),
            pystray.MenuItem(
                "液态玻璃风格",
                pystray.Menu(
                    pystray.MenuItem(
                        "深色玻璃",
                        lambda icon, item: c.set_glass_theme("dark"),
                        checked=lambda item: c.config.get("glass_theme") == "dark",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        "浅色玻璃",
                        lambda icon, item: c.set_glass_theme("light"),
                        checked=lambda item: c.config.get("glass_theme") == "light",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        "跟随系统",
                        lambda icon, item: c.set_glass_theme("auto"),
                        checked=lambda item: c.config.get("glass_theme") == "auto",
                        radio=True,
                    ),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "打开 Excel 原表",
                lambda icon, item: threading.Thread(
                    target=c.open_excel, daemon=True, name="OpenExcelThread"
                ).start(),
            ),
            pystray.MenuItem(
                "打开数据文件夹",
                lambda icon, item: threading.Thread(
                    target=c.open_data_folder, daemon=True, name="OpenFolderThread"
                ).start(),
            ),
            pystray.MenuItem(
                "重置位置与尺寸",
                lambda icon, item: c.reset_geometry(),
            ),
            pystray.MenuItem(
                "开机自动启动",
                lambda icon, item: c.toggle_autostart(),
                checked=lambda item: c.is_autostart_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "退出小组件",
                lambda icon, item: threading.Thread(
                    target=c.quit_app, daemon=True, name="QuitAppThread"
                ).start(),
            ),
        )

    def start(self):
        self.icon = pystray.Icon(
            "health_glass_widget",
            create_health_tray_icon(64),
            "每日运动与健康 液态玻璃小组件",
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
