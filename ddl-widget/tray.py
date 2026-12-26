import threading
from PIL import Image, ImageDraw
import pystray


def create_ddl_tray_icon(size=64):
    """Draw a liquid-glass rounded icon with an iOS calendar & checkmark badge."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 4
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=16,
        fill=(18, 24, 34, 240),
        outline=(255, 255, 255, 136),
        width=2,
    )
    draw.rounded_rectangle(
        [pad + 3, pad + 3, size - pad - 3, size // 2],
        radius=12,
        fill=(255, 255, 255, 28),
    )
    draw.rounded_rectangle(
        [15, 15, 49, 24],
        radius=4,
        fill=(10, 132, 255, 255),
    )
    draw.rounded_rectangle(
        [15, 22, 49, 49],
        radius=6,
        outline=(235, 240, 250, 220),
        width=2,
    )
    draw.line([(23, 36), (29, 42), (41, 30)], fill=(48, 209, 88, 255), width=4, joint="curve")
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
                lambda item: self._t("立即巡检项目与壁纸", "Scan Projects & Wallpaper"),
                lambda icon, item: c.refresh_async(force_wallpaper=True),
                default=True,
            ),
            pystray.MenuItem(
                lambda item: self._t("复制项目整理话术", "Copy Wrap-Up Prompt"),
                lambda icon, item: c.copy_global_prompt(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: (
                    self._t("收起为桌面小卡", "Collapse to Compact")
                    if c.mode == "expanded"
                    else self._t("展开 DDL 与体检面板", "Expand DDL & Project Panel")
                ),
                lambda icon, item: c.toggle_mode(),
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
                        "English",
                        lambda icon, item: c.set_language("en"),
                        checked=lambda item: c.config.get("language", "en") == "en",
                        radio=True,
                    ),
                    pystray.MenuItem(
                        "中文",
                        lambda icon, item: c.set_language("zh"),
                        checked=lambda item: c.config.get("language", "en") == "zh",
                        radio=True,
                    ),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: self._t("打开项目总文件夹", "Open Projects Folder"),
                lambda icon, item: threading.Thread(
                    target=c.open_projects_root, daemon=True, name="OpenRootThread"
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
            "ddl_glass_widget",
            create_ddl_tray_icon(64),
            "DDL & Project Alerts",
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
