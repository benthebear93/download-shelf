/* SPDX-License-Identifier: MIT */
'use strict';

const {Clutter, Gio, GLib, St} = imports.gi;
const Main = imports.ui.main;
const PanelMenu = imports.ui.panelMenu;
const ExtensionUtils = imports.misc.extensionUtils;

let button = null;
let extensionPath = null;

function launch(args) {
    try {
        // Argument vector, not a shell command: paths need no shell escaping.
        const process = Gio.Subprocess.new(
            ['/usr/bin/python3', GLib.build_filenamev([extensionPath, 'app', 'main.py']), ...args],
            Gio.SubprocessFlags.NONE);
        process.wait_check_async(null, (source, result) => {
            try {
                source.wait_check_finish(result);
            } catch (error) {
                logError(error, 'Download Shelf');
                if (args[0] !== '--quit')
                    Main.notifyError('Download Shelf', 'Could not open the Downloads panel. See the session log.');
            }
        });
    } catch (error) {
        logError(error, 'Download Shelf');
        Main.notifyError('Download Shelf', error.message);
    }
}

function toggle() {
    const [x, y] = button.get_transformed_position();
    const [width, height] = button.get_transformed_size();
    const monitor = Main.layoutManager.findMonitorForActor(button);
    if (!monitor)
        return;
    const area = global.workspace_manager.get_active_workspace()
        .get_work_area_for_monitor(monitor.index);
    // Shell stage coordinates are physical pixels on X11; GTK uses logical pixels.
    const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
    const logical = values => values.map(value => Math.round(value / scale));
    launch(['--toggle', '--anchor', JSON.stringify(logical([x, y, width, height])),
        '--workarea', JSON.stringify(logical([area.x, area.y, area.width, area.height]))]);
}

function init() {}

function enable() {
    extensionPath = ExtensionUtils.getCurrentExtension().path;
    button = new PanelMenu.Button(0.0, 'Downloads', true);
    button.add_child(new St.Icon({
        icon_name: 'folder-download-symbolic',
        style_class: 'system-status-icon',
    }));
    button.accessible_name = 'Downloads';
    button.connect('button-press-event', (_actor, event) => {
        if (event.get_button() === Clutter.BUTTON_PRIMARY) {
            toggle();
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    });
    button.connect('key-press-event', (_actor, event) => {
        if ([Clutter.KEY_Return, Clutter.KEY_KP_Enter, Clutter.KEY_space].includes(event.get_key_symbol())) {
            toggle();
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    });
    Main.panel.addToStatusArea('upperbar-downloads', button, 0, 'right');
}

function disable() {
    if (button)
        button.destroy();
    button = null;
    launch(['--quit']);
    extensionPath = null;
}
