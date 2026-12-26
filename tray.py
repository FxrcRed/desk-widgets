import threading
from PIL import Image, ImageDraw
import pystray


def create_glass_tray_icon(size=64):
    """Draw a crisp liquid-glass inspired multi-glow token widget icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 4
    r = 16
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=r,
        fill=(18, 24, 38, 238),
        outline=(255, 255, 255, 130),
        width=2,
    )
    draw.rounded_rectangle(
        [pad + 3, pad + 3, size - pad - 3, size // 2],
        radius=12,
        fill=(255, 255, 255, 26),
    )

    bars = [
        (16, 30, 24, 50, (10, 132, 255, 255)),
        (28, 18, 36, 50, (48, 209, 88, 255)),
        (40, 25, 48, 50, (94, 92, 230, 255)),
    ]
    for x1, y1, x2, y2, col in bars:
        draw.rounded_rectangle([x1, y1, x2, y2], radius=4, fill=col)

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
                lambda item: self._t("刷新统计与壁纸", "Refresh Stats & Wallpaper"),
                lambda icon, item: c.refresh_async(write_html=True),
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
                lambda item: self._t("含历史数据（Claude Code）", "Include Claude Archive"),
                lambda icon, item: c.toggle_include_history(),
                checked=lambda item: bool(c.config.get("include_history")),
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
                lambda item: self._t("打开桌面完整看板", "Open Full HTML Dashboard"),
                lambda icon, item: threading.Thread(
                    target=c.open_desktop_dashboard, daemon=True, name="OpenDashboardThread"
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
            "token_glass_widget",
            create_glass_tray_icon(64),
            "AI Token Widget",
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
