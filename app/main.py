#!/usr/bin/python3
"""Download Shelf: a small native GTK file drag source for GNOME 42/46 on X11."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from files import (Entry, TrashResult, filter_entries, finish_move, format_age,
                   format_size, popup_geometry, scan_directory, trash_entries)

APP_ID = "io.github.local.UpperbarDownloads"


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--toggle", action="store_true")
    action.add_argument("--show", action="store_true")
    action.add_argument("--quit", action="store_true")
    parser.add_argument("--directory", type=Path, help="Use a different Downloads directory")
    parser.add_argument("--anchor", type=rectangle, help="Panel button [x,y,width,height], logical pixels")
    parser.add_argument("--workarea", type=rectangle, help="Monitor work area [x,y,width,height]")
    parser.add_argument("--standalone", action="store_true", help="Run separately without session D-Bus")
    parser.add_argument("--diagnose", action="store_true", help="Print environment checks without starting the app")
    return parser.parse_args(argv)


def rectangle(value):
    try:
        data = json.loads(value)
        if (not isinstance(data, list) or len(data) != 4
                or any(type(n) is not int for n in data) or data[2] <= 0 or data[3] <= 0):
            raise ValueError()
        return data
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("Expected [x,y,width,height] with positive dimensions")


def downloads_directory():
    return Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
                or str(Path.home() / "Downloads"))


def icon_for(entry):
    if entry.is_directory:
        return Gio.ThemedIcon.new("folder-symbolic")
    content_type, _uncertain = Gio.content_type_guess(entry.name, None)
    return Gio.content_type_get_symbolic_icon(content_type or "application/octet-stream")


class DownloadsWindow(Gtk.ApplicationWindow):
    def __init__(self, application, directory):
        super().__init__(application=application, title="Downloads")
        self.directory = directory.absolute()
        self.entries = []
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="downloads")
        self.closed = False
        self.monitor = None
        self.monitor_path = None
        self.refresh_timer = 0
        self.focus_timer = 0
        self.scanning = False
        self.dirty = True
        self.dragging = False
        self.drag_failed = False
        self.drag_snapshot = ()
        self.delete_requested = False
        self.trashing = False
        self.delete_key_down = False
        self.press_xy = None
        self.deferred_selection = None
        self.last_focus_hide = 0.0
        self.standalone = application.standalone
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_default_size(460, 560)
        self.get_style_context().add_class("downloads")

        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.connect("delete-event", self._delete_window)
        self.connect("focus-out-event", self._focus_out)
        self.connect("key-press-event", self._key_press)
        self.connect("key-release-event", self._key_release)

        surface = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        surface.get_style_context().add_class("surface")
        self.add(surface)
        header = Gtk.Box(spacing=10)
        header.get_style_context().add_class("header")
        surface.pack_start(header, False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title = Gtk.Label(label="Downloads", xalign=0)
        title.get_style_context().add_class("heading")
        titles.pack_start(title, False, False, 0)
        self.subtitle = Gtk.Label(label="Recently modified", xalign=0)
        self.subtitle.get_style_context().add_class("subtitle")
        titles.pack_start(self.subtitle, False, False, 0)
        header.pack_start(titles, True, True, 0)
        header.pack_end(self._icon_button("window-close-symbolic", "Close · Esc", lambda *_: self.hide()), False, False, 0)
        header.pack_end(self._icon_button("folder-open-symbolic", "Open Downloads folder · Ctrl+O", self._open_folder), False, False, 0)
        self.trash_button = self._icon_button("user-trash-symbolic", "Move selected items to Trash · Delete", self._trash_selected)
        self.trash_button.set_sensitive(False)
        header.pack_end(self.trash_button, False, False, 0)

        self.search = Gtk.SearchEntry(placeholder_text="Find a download…")
        self.search.get_style_context().add_class("search")
        self.search.set_tooltip_text("Filter by filename · Ctrl+F")
        self.search.connect("search-changed", lambda *_: self._render())
        self.search.connect("key-press-event", self._search_key)
        surface.pack_start(self.search, False, False, 0)

        self.message = Gtk.InfoBar(show_close_button=True, message_type=Gtk.MessageType.WARNING)
        self.message.set_no_show_all(True)
        self.message.connect("response", lambda *_: self.message.hide())
        self.message_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=44)
        self.message.get_content_area().add(self.message_label)
        surface.pack_start(self.message, False, False, 0)

        self.stack = Gtk.Stack()
        surface.pack_start(self.stack, True, True, 0)
        self.model = Gtk.ListStore(Gio.Icon, str, object, str)
        self.tree = Gtk.TreeView(model=self.model, headers_visible=False, enable_search=False)
        self.tree.set_activate_on_single_click(False)
        self.tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.tree.get_selection().connect("changed", self._selection_changed)
        self.tree.connect("row-activated", self._row_activated)
        self.tree.connect("key-press-event", self._tree_key)
        self.tree.set_tooltip_column(3)

        column = Gtk.TreeViewColumn()
        icon = Gtk.CellRendererPixbuf(xpad=12, ypad=8)
        icon.set_property("stock-size", Gtk.IconSize.LARGE_TOOLBAR)
        column.pack_start(icon, False)
        column.add_attribute(icon, "gicon", 0)
        text = Gtk.CellRendererText(ypad=8, width_chars=34, ellipsize=Pango.EllipsizeMode.MIDDLE)
        column.pack_start(text, True)
        column.add_attribute(text, "markup", 1)
        column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        column.set_expand(True)
        self.tree.append_column(column)
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.add(self.tree)
        self.stack.add_named(self.scroller, "files")

        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                        valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        empty.get_style_context().add_class("empty")
        empty_icon = Gtk.Image.new_from_icon_name("folder-download-symbolic", Gtk.IconSize.DIALOG)
        empty_icon.set_opacity(0.4)
        empty.pack_start(empty_icon, False, False, 0)
        self.empty_title = Gtk.Label(label="Loading downloads…")
        self.empty_description = Gtk.Label(label="", wrap=True, justify=Gtk.Justification.CENTER)
        self.empty_description.get_style_context().add_class("hint")
        empty.pack_start(self.empty_title, False, False, 0)
        empty.pack_start(self.empty_description, False, False, 0)
        self.stack.add_named(empty, "empty")
        self.stack.set_visible_child_name("empty")

        footer = Gtk.Box(spacing=8)
        footer.get_style_context().add_class("footer")
        self.status = Gtk.Label(label="Drag to an app or folder", xalign=0)
        self.status.get_style_context().add_class("hint")
        footer.pack_start(self.status, True, True, 0)
        hint = Gtk.Label(label="Double-click to open")
        hint.get_style_context().add_class("hint")
        footer.pack_end(hint, False, False, 0)
        surface.pack_end(footer, False, False, 0)

        self.tree.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                             | Gdk.EventMask.POINTER_MOTION_MASK)
        self.tree.connect("button-press-event", self._button_press)
        self.tree.connect("button-release-event", self._button_release)
        self.tree.connect("motion-notify-event", self._motion)
        self.tree.connect("drag-begin", self._drag_begin)
        self.tree.connect("drag-data-get", self._drag_data_get)
        self.tree.connect("drag-data-delete", self._drag_data_delete)
        self.tree.connect("drag-failed", self._drag_failed)
        self.tree.connect("drag-end", self._drag_end)
        self.drag_targets = Gtk.TargetList.new([Gtk.TargetEntry.new("text/uri-list", 0, 0)])
        self._configure_monitor()

    @staticmethod
    def _icon_button(icon_name, tooltip, callback):
        button = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_tooltip_text(tooltip)
        button.get_accessible().set_name(tooltip.split(" · ")[0])
        button.get_style_context().add_class("icon-button")
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", callback)
        return button

    def show_panel(self, anchor=None, workarea=None, toggle=False):
        if toggle and (self.get_visible() or time.monotonic() - self.last_focus_hide < 0.5):
            self.hide()
            return
        self.delete_key_down = False
        if not workarea:
            display = self.get_display()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            area = monitor.get_workarea()
            workarea = [area.x, area.y, area.width, area.height]
        x, y, width, height = popup_geometry(anchor, workarea)
        self.set_size_request(width, height)
        self.resize(width, height)
        self.move(x, y)
        self.show_all()
        self.message.hide()
        self.present()
        self.tree.grab_focus()
        self._configure_monitor()
        self.refresh()

    def _delete_window(self, *_args):
        if self.standalone:
            self.get_application().quit()
        else:
            self.hide()
        return True

    def _focus_out(self, *_args):
        if self.focus_timer:
            GLib.source_remove(self.focus_timer)
        self.focus_timer = GLib.timeout_add(160, self._dismiss_if_inactive)
        return False

    def _dismiss_if_inactive(self):
        self.focus_timer = 0
        if self.get_visible() and not self.is_active() and not self.dragging:
            self.last_focus_hide = time.monotonic()
            self.hide()
        return GLib.SOURCE_REMOVE

    def _key_press(self, _widget, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if event.keyval == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
                self.tree.grab_focus()
            else:
                self.hide()
            return True
        if ctrl and event.keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.search.grab_focus()
            return True
        if ctrl and event.keyval in (Gdk.KEY_o, Gdk.KEY_O):
            self._open_folder()
            return True
        if event.keyval == Gdk.KEY_F5:
            self.refresh()
            return True
        return False

    def _search_key(self, _widget, event):
        if event.keyval in (Gdk.KEY_Down, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.tree.grab_focus()
            selected = self.selected_entries()
            if event.keyval != Gdk.KEY_Down and selected:
                self._open_uri(selected[0].uri)
            return True
        return False

    def _tree_key(self, _widget, event):
        modifiers = (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                     | Gdk.ModifierType.MOD1_MASK | Gdk.ModifierType.SUPER_MASK
                     | Gdk.ModifierType.META_MASK)
        if event.keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete) and not (event.state & modifiers):
            # Holding Delete must not start a new batch after the list refreshes.
            if not self.delete_key_down:
                self.delete_key_down = True
                self._trash_selected()
            return True
        return False

    def _key_release(self, _widget, event):
        if event.keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self.delete_key_down = False
        return False

    def selected_entries(self):
        model, paths = self.tree.get_selection().get_selected_rows()
        return [model[path][2] for path in paths]

    def _selection_changed(self, *_args):
        count = self.tree.get_selection().count_selected_rows()
        self.trash_button.set_sensitive(count > 0 and not self.trashing and not self.dragging)
        if self.trashing:
            self.status.set_text("Moving to Trash…")
        else:
            self.status.set_text(f"{count} selected · drag to send" if count > 1 else "Drag to an app or folder")

    def _trash_selected(self, *_args):
        if self.closed or self.trashing or self.dragging:
            return
        snapshot = tuple(self.selected_entries())
        if not snapshot:
            return
        self.trashing = True
        self.tree.set_sensitive(False)
        self.search.set_sensitive(False)
        self._selection_changed()
        def trash(path):
            Gio.File.new_for_path(str(path)).trash(None)
        future = self.executor.submit(trash_entries, snapshot, trash)
        def completed(result):
            try:
                outcome = result.result()
            except Exception as error:
                outcome = TrashResult((), (f"Could not move items to Trash: {error}",))
            if not self.closed:
                GLib.idle_add(self._trash_finished, outcome)
        future.add_done_callback(completed)

    def _trash_finished(self, result):
        self.trashing = False
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.tree.set_sensitive(True)
        self.search.set_sensitive(True)
        self._selection_changed()
        self.refresh()
        count = len(result.trashed)
        summary = f"Moved {count} {'item' if count == 1 else 'items'} to Trash."
        if result.problems:
            details = list(result.problems[:3])
            if len(result.problems) > 3:
                details.append(f"…and {len(result.problems) - 3} more.")
            self._show_error("\n".join(([summary] if count else []) + details))
        else:
            self._show_message(summary if count else "Selected items no longer exist.", Gtk.MessageType.INFO)
        self.tree.grab_focus()
        return GLib.SOURCE_REMOVE

    def _row_activated(self, _tree, path, _column):
        if not self.dragging:
            self._open_uri(self.model[path][2].uri)

    def _open_folder(self, *_args):
        self._open_uri(self.directory.as_uri())

    def _open_uri(self, uri):
        def finished(_source, result):
            try:
                Gio.AppInfo.launch_default_for_uri_finish(result)
                self.hide()
            except GLib.Error as error:
                self._show_error(str(error))
        Gio.AppInfo.launch_default_for_uri_async(uri, self.get_display().get_app_launch_context(),
                                              None, finished)

    def _show_error(self, message):
        self._show_message(message, Gtk.MessageType.WARNING)

    def _show_message(self, message, message_type):
        self.message.set_message_type(message_type)
        self.message_label.set_text(message)
        self.message_label.show()
        self.message.show()

    def _configure_monitor(self):
        target = self.directory if self.directory.is_dir() else self.directory.parent
        if self.monitor and self.monitor_path == target:
            return
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None
        try:
            self.monitor = Gio.File.new_for_path(str(target)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self.monitor_path = target
            self.monitor.connect("changed", self._changed)
        except GLib.Error:
            self.monitor_path = None  # Refresh on every open still works.

    def _changed(self, *_args):
        self.dirty = True
        if self.refresh_timer:
            GLib.source_remove(self.refresh_timer)
        self.refresh_timer = GLib.timeout_add(300, self._debounced_refresh)

    def _debounced_refresh(self):
        self.refresh_timer = 0
        if self.get_visible() and not self.dragging and not self.trashing:
            self._configure_monitor()
            self.refresh()
        return GLib.SOURCE_REMOVE

    def refresh(self):
        if self.closed:
            return
        self.dirty = True
        if self.dragging or self.trashing or self.scanning:
            return
        self.dirty = False
        self.scanning = True
        future = self.executor.submit(scan_directory, self.directory)

        def completed(result):
            try:
                entries, error = result.result(), None
            except OSError as exception:
                entries, error = [], str(exception)
            except Exception as exception:
                entries, error = [], f"Could not load downloads: {exception}"
            if not self.closed:
                GLib.idle_add(self._loaded, entries, error)
        future.add_done_callback(completed)

    def _loaded(self, entries, error):
        self.scanning = False
        if self.closed:
            return GLib.SOURCE_REMOVE
        if self.dragging or self.trashing:
            self.dirty = True
            return GLib.SOURCE_REMOVE
        self.entries = entries
        self._render()
        if error:
            self.empty_title.set_text("Couldn’t read Downloads")
            self.empty_description.set_text("Open the folder to check its location and permissions.")
            self._show_error(error)
        if self.dirty and self.get_visible():
            self.refresh()
        return GLib.SOURCE_REMOVE

    def _render(self):
        if self.dragging or self.trashing or self.closed:
            return
        selected = {e.path for e in self.selected_entries()}
        scroll = self.scroller.get_vadjustment().get_value()
        entries = filter_entries(self.entries, self.search.get_text())
        self.model.clear()
        for entry in entries:
            detail = "Folder" if entry.is_directory else format_size(entry.size)
            name = GLib.markup_escape_text(entry.name)
            age = format_age(entry.modified_ns)
            markup = f'<span weight="medium">{name}</span>\n<span size="small" alpha="65%">{detail}  ·  {age}</span>'
            iterator = self.model.append([icon_for(entry), markup, entry, name])
            if entry.path in selected:
                self.tree.get_selection().select_iter(iterator)
        if entries:
            self.stack.set_visible_child_name("files")
            if not self.tree.get_selection().count_selected_rows():
                self.tree.get_selection().select_path(Gtk.TreePath.new_first())
        else:
            self.stack.set_visible_child_name("empty")
            searching = bool(self.search.get_text())
            self.empty_title.set_text("No matching downloads" if searching else "No downloads yet")
            self.empty_description.set_text("Try another filename." if searching else "Completed downloads will appear here.")
        self.subtitle.set_text(f"{len(entries)} items · Recently modified")
        self._selection_changed()
        def restore_scroll():
            if not self.closed:
                adjustment = self.scroller.get_vadjustment()
                adjustment.set_value(min(scroll, max(0, adjustment.get_upper() - adjustment.get_page_size())))
            return GLib.SOURCE_REMOVE
        GLib.idle_add(restore_scroll)

    def _button_press(self, tree, event):
        self.press_xy = None
        self.deferred_selection = None
        if event.button != 1:
            return False
        hit = tree.get_path_at_pos(int(event.x), int(event.y))
        if not hit:
            return False
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self._open_uri(self.model[hit[0]][2].uri)
            return True
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        self.press_xy = (int(event.x), int(event.y))
        path = hit[0]
        modifiers = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        selection = tree.get_selection()
        if (not (event.state & modifiers) and selection.path_is_selected(path)
                and selection.count_selected_rows() > 1):
            # Preserve a multi-selection on press; collapse it only on a real click.
            self.deferred_selection = path.copy()
            tree.grab_focus()
            return True
        return False

    def _button_release(self, tree, event):
        if event.button == 1:
            if self.deferred_selection is not None and not self.dragging:
                tree.set_cursor(self.deferred_selection)
            self.press_xy = None
            self.deferred_selection = None
        return False

    def _motion(self, tree, event):
        if self.dragging or self.trashing or self.press_xy is None or not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            return False
        if not tree.drag_check_threshold(*self.press_xy, int(event.x), int(event.y)):
            return False
        self.drag_snapshot = tuple(self.selected_entries())
        if not self.drag_snapshot:
            return False
        self.dragging = True
        self.drag_failed = False
        self.delete_requested = False
        actions = Gdk.DragAction.COPY | Gdk.DragAction.LINK
        if not any(entry.is_directory for entry in self.drag_snapshot):
            actions |= Gdk.DragAction.MOVE
        tree.drag_begin_with_coordinates(self.drag_targets, actions, 1, event, -1, -1)
        return True

    def _drag_begin(self, _tree, context):
        if self.drag_snapshot:
            icon = icon_for(self.drag_snapshot[0]) if len(self.drag_snapshot) == 1 else Gio.ThemedIcon.new("edit-copy-symbolic")
            Gtk.drag_set_icon_gicon(context, icon, 0, 0)

    def _drag_data_get(self, tree, _context, data, _info, _time):
        # GTK encodes standard file URIs; Unicode, spaces and # remain valid filenames.
        data.set_uris([entry.uri for entry in self.drag_snapshot])
        GObject.signal_stop_emission_by_name(tree, "drag-data-get")

    def _drag_data_delete(self, tree, context):
        GObject.signal_stop_emission_by_name(tree, "drag-data-delete")
        if self.delete_requested or context.get_selected_action() != Gdk.DragAction.MOVE:
            return
        self.delete_requested = True
        snapshot = self.drag_snapshot
        def trash(path):
            Gio.File.new_for_path(str(path)).trash(None)
        future = self.executor.submit(finish_move, snapshot, trash)
        def completed(result):
            problems = result.result()
            if problems and not self.closed:
                GLib.idle_add(self._move_problem, "\n".join(problems))
        future.add_done_callback(completed)

    def _move_problem(self, message):
        if not self.closed:
            self.show_panel()
            self._show_error(message)
        return GLib.SOURCE_REMOVE

    def _drag_failed(self, _tree, _context, _result):
        self.drag_failed = True
        return False  # GTK supplies its standard failed-drop feedback.

    def _drag_end(self, _tree, _context):
        self.dragging = False
        self.press_xy = None
        self.deferred_selection = None
        self.drag_snapshot = ()
        if self.drag_failed:
            self.present()
            self.refresh()
        else:
            self.hide()
            self.dirty = True

    def close_resources(self):
        self.closed = True
        if self.monitor:
            self.monitor.cancel()
        for source in (self.refresh_timer, self.focus_timer):
            if source:
                GLib.source_remove(source)
        self.executor.shutdown(wait=False, cancel_futures=True)


class DownloadsApplication(Gtk.Application):
    def __init__(self, standalone=False):
        flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        if standalone:
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=APP_ID, flags=flags)
        self.standalone = standalone
        self.window = None
        self.held = False

    def do_command_line(self, command):
        try:
            options = parse_args(command.get_arguments()[1:])
        except SystemExit as error:
            return int(error.code)
        if options.quit:
            self.quit()
            return 0
        directory = (options.directory or downloads_directory()).absolute()
        if self.window is None:
            self.window = DownloadsWindow(self, directory)
            self.hold()
            self.held = True
        elif directory != self.window.directory:
            print("A different Downloads directory is already open. Use --standalone for a separate preview.", file=sys.stderr)
            return 1
        self.window.show_panel(options.anchor, options.workarea, options.toggle)
        return 0

    def do_shutdown(self):
        if self.window:
            self.window.close_resources()
        if self.held:
            self.release()
        Gtk.Application.do_shutdown(self)


def main():
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Download Shelf")
    options = parse_args(sys.argv[1:])
    if options.diagnose:
        directory = (options.directory or downloads_directory()).absolute()
        try:
            count, error = len(scan_directory(directory)), None
        except OSError as exception:
            count, error = None, str(exception)
        print(json.dumps({"gtk": f"{Gtk.MAJOR_VERSION}.{Gtk.MINOR_VERSION}.{Gtk.MICRO_VERSION}",
                          "session": os.environ.get("XDG_SESSION_TYPE"),
                          "directory": str(directory), "visible_items": count,
                          "directory_error": error,
                          "display_available": Gtk.init_check([])[0]}, indent=2))
        return 0 if not error else 1
    if not Gtk.init_check([])[0]:
        print("Cannot connect to your desktop display. Run this command in a terminal in your GNOME session.", file=sys.stderr)
        return 1
    application = DownloadsApplication(options.standalone)
    return application.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
