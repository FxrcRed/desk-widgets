"""One bilingual notification-area icon for Desk Widgets."""
import threading

from PIL import Image, ImageDraw
from pystray import Icon, Menu, MenuItem as Item


def create_tray_icon():
    # Oversample the rim and preserve a full pixel of separation at 16×16.
    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)

    def tile(box, radius, top, bottom):
        x, y, r, b = (v * 4 for v in box)
        mask = Image.new("L", image.size)
        ImageDraw.Draw(mask).rounded_rectangle((x, y, r, b), radius * 4, fill=255)
        layer = Image.new("RGBA", image.size)
        pen = ImageDraw.Draw(layer)
        for row in range(y, b + 1):
            t = (row - y) / (b - y)
            color = tuple(round(a + (z - a) * t) for a, z in zip(top, bottom))
            pen.line((x, row, r, row), fill=color)
        image.paste(layer, mask=mask)

    tile((1, 1, 63, 63), 16, (180, 199, 220), (68, 79, 101))
    tile((2, 2, 62, 62), 15, (65, 78, 102), (13, 17, 30))
    draw.line((68, 9, 184, 9), fill=(230, 242, 255, 235), width=4)
    tile((11, 12, 29, 52), 6, (100, 209, 255), (10, 126, 255))
    tile((35, 12, 53, 29), 5, (142, 255, 169), (48, 209, 88))
    tile((35, 35, 53, 52), 5, (214, 171, 255), (153, 93, 255))
    return image.resize((64, 64), Image.Resampling.LANCZOS)


class UnifiedTray:
    def __init__(self, host):
        self.host = host
        self.icon = None
        self._thread = None
        self._ready = threading.Event()
        self._stopping = threading.Event()
        self._lock = threading.Lock()

    def _build_menu(self):
        host = self.host
        token, health, ddl = (host.controllers[n] for n in ("token", "health", "ddl"))
        tracker = health.tracker
        sep = Menu.SEPARATOR

        def label(zh, en):
            return lambda _: zh if host.config.get("language") == "zh" else en

        def action(zh, en, fn, **props):
            return Item(label(zh, en), lambda: fn(), **props)

        def visibility(name, title):
            return Item(title, lambda: host.set_widget_visible(name, not host.is_widget_visible(name)),
                        checked=lambda _: host.is_widget_visible(name))

        def choice(key, value, title):
            return Item(title, lambda: host.set_preference(key, value), radio=True,
                        checked=lambda _: host.config.get(key) == value)

        def language(card):
            def option(lang, title):
                return Item(title, lambda: card.set_language(lang), radio=True,
                            checked=lambda _: card.config.get("language") == lang)

            return Item("语言 / Language", Menu(option("zh", "中文"), option("en", "English")))

        def mode(card):
            return Item(lambda item: (label("收起", "Collapse") if card.mode == "expanded"
                                      else label("展开", "Expand"))(item),
                        card.toggle_mode, enabled=lambda _: host.is_widget_visible(card.widget_id))

        def reset(card):
            return action("重置位置", "Reset Position", card.reset_geometry)

        def active():
            return tracker.phase in ("reminding", "resting", "snoozed")

        reminder = Menu(
            action("开启久坐提醒", "Enable Reminder", health.toggle_reminder_enabled,
                   checked=lambda _: health.config.get("reminder_enabled")),
            action("提醒音效", "Reminder Sounds", lambda: health.toggle_audio("sound_enabled"),
                   checked=lambda _: health.config.get("sound_enabled")),
            action("休息音乐", "Break Music", lambda: health.toggle_audio("bgm_enabled"),
                   checked=lambda _: health.config.get("bgm_enabled")),
            sep,
            Item(lambda i: (label("开始下一轮", "Start Next") if tracker.phase == "break_done"
                            else label("立即休息", "Start Break"))(i),
                 lambda: tracker.start_next_session() if tracker.phase == "break_done" else tracker.start_break_now(),
                 enabled=lambda _: health.config.get("reminder_enabled") and tracker.phase != "resting"),
            action("预览提醒条", "Preview", tracker.preview_reminder,
                   enabled=lambda _: host.is_widget_visible("health")),
            action("稍后提醒", "Snooze", tracker.snooze, enabled=lambda _: active()),
            Item(lambda i: (label("跳过休息", "Skip Break") if active()
                            else label("重置计时", "Reset Timer"))(i), tracker.skip_or_reset),
        )
        titles = {
            "token": label("AI 用量", "AI Token"),
            "health": label("每日健康", "Daily Health"),
            "ddl": label("DDL 与项目", "DDL & Projects"),
        }
        return Menu(
            action("全部刷新（含壁纸）", "Refresh All & Wallpaper", host.refresh_all, default=True),
            sep,
            Item(label("显示小组件", "Visible Widgets"),
                 Menu(*(visibility(k, title) for k, title in titles.items()))),
            Item(label("玻璃主题", "Glass Theme"), Menu(
                choice("glass_theme", "dark", label("深色", "Dark")),
                choice("glass_theme", "light", label("浅色", "Light")),
                choice("glass_theme", "clear", label("清透水滴", "Clear")),
                choice("glass_theme", "auto", label("跟随系统", "Auto")),
            )),
            Item("托盘语言 / Tray Language", Menu(
                choice("language", "zh", "中文"), choice("language", "en", "English"),
            )),
            sep,
            Item(titles["token"], Menu(
                mode(token), language(token),
                action("包含 Claude 历史归档", "Include Claude Archive", token.toggle_include_history,
                       checked=lambda _: token.config.get("include_history")),
                action("打开完整 HTML 看板", "Open Full HTML Dashboard", token.open_desktop_dashboard),
                reset(token),
            )),
            Item(titles["health"], Menu(
                mode(health), language(health),
                Item(label("久坐起身提醒", "Stand-Up Reminder"), reminder),
                action("隐私遮罩", "Privacy Mask", health.toggle_privacy_mask,
                       checked=lambda _: health._get_privacy_mask(),
                       enabled=lambda _: health.mode == "expanded" and host.is_widget_visible("health")),
                action("打开 Excel 工作簿", "Open Excel Workbook", health.open_excel),
                action("打开数据目录", "Open Data Folder", health.open_data_folder),
                reset(health),
            )),
            Item(titles["ddl"], Menu(
                mode(ddl), language(ddl),
                action("复制收尾提示词", "Copy Wrap-Up Prompt", ddl.copy_global_prompt),
                action("打开项目目录", "Open Projects Folder", ddl.open_projects_root),
                reset(ddl),
            )),
            sep,
            action("重置全部位置和尺寸", "Reset All Positions & Sizes", host.reset_all),
            action("开机自启", "Launch at Startup", host.toggle_autostart,
                   checked=lambda _: host.is_autostart_enabled()),
            sep,
            action("退出 Desk Widgets", "Quit Desk Widgets", host.quit_all),
        )

    def start(self):
        def setup(icon):
            icon.visible = True
            self._ready.set()
            if self._stopping.is_set():
                icon.stop()

        self.icon = Icon("DeskWidgets", create_tray_icon(), "Desk Widgets", self._build_menu())
        self._thread = threading.Thread(target=self.icon.run, args=(setup,), daemon=True, name="UnifiedTray")
        self._thread.start()

    def update_menu(self):
        with self._lock:
            if self._ready.is_set() and not self._stopping.is_set():
                self.icon.update_menu()

    def stop(self):
        self._stopping.set()
        if self._ready.is_set():
            self.icon.stop()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
