/* SPDX-License-Identifier: MIT */
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

export default class DownloadShelfExtension extends Extension {
    enable() {
        this._button = new PanelMenu.Button(0.0, 'Downloads', true);
        this._button.add_child(new St.Icon({
            icon_name: 'folder-download-symbolic',
            style_class: 'system-status-icon',
        }));
        this._button.accessible_name = 'Downloads';
        this._button.connect('button-press-event', (_actor, event) => {
            if (event.get_button() === Clutter.BUTTON_PRIMARY) {
                this._toggle();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });
        this._button.connect('key-press-event', (_actor, event) => {
            if ([Clutter.KEY_Return, Clutter.KEY_KP_Enter, Clutter.KEY_space].includes(event.get_key_symbol())) {
                this._toggle();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });
        Main.panel.addToStatusArea('upperbar-downloads', this._button, 0, 'right');
    }

    _toggle() {
        const [x, y] = this._button.get_transformed_position();
        const [width, height] = this._button.get_transformed_size();
        const monitor = Main.layoutManager.findMonitorForActor(this._button);
        if (!monitor)
            return;
        const area = global.workspace_manager.get_active_workspace()
            .get_work_area_for_monitor(monitor.index);
        // X11 Shell coordinates are physical pixels; GTK uses logical pixels.
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const logical = values => values.map(value => Math.round(value / scale));
        this._launch(['--toggle', '--anchor', JSON.stringify(logical([x, y, width, height])),
            '--workarea', JSON.stringify(logical([area.x, area.y, area.width, area.height]))]);
    }

    _launch(args) {
        try {
            const process = Gio.Subprocess.new(
                ['/usr/bin/python3', GLib.build_filenamev([this.path, 'app', 'main.py']), ...args],
                Gio.SubprocessFlags.NONE);
            process.wait_check_async(null, (source, result) => {
                try {
                    source.wait_check_finish(result);
                } catch (error) {
                    console.error('Download Shelf:', error);
                    if (this._button && args[0] !== '--quit')
                        Main.notifyError('Download Shelf', 'Could not open the Downloads panel. See the session log.');
                }
            });
        } catch (error) {
            console.error('Download Shelf:', error);
            if (args[0] !== '--quit')
                Main.notifyError('Download Shelf', error.message);
        }
    }

    disable() {
        this._button?.destroy();
        this._button = null;
        this._launch(['--quit']);
    }
}
