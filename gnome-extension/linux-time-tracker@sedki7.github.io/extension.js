// Linux Time Tracker companion extension.
//
// On Wayland, ordinary programs can't see which window has focus. This
// extension runs inside GNOME Shell and answers one D-Bus method,
// io.github.sedki7.TimeTracker.GetFocus, on the session bus under the
// org.gnome.Shell name. It returns a JSON string with the focused app,
// the idle time and whether the screen is locked. It keeps no data itself.

import Gio from 'gi://Gio';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OBJECT_PATH = '/io/github/sedki7/TimeTracker';
const INTERFACE_XML = `
<node>
  <interface name="io.github.sedki7.TimeTracker">
    <method name="GetFocus">
      <arg type="s" direction="out" name="json"/>
    </method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>`;

class TimeTrackerService {
    get Version() {
        return 1;
    }

    GetFocus() {
        const info = {
            app_id: '',
            app_name: '',
            wm_class: '',
            idle_ms: 0,
            locked: false,
        };

        try {
            info.locked = Boolean(Main.sessionMode?.isLocked) ||
                Boolean(Main.screenShield?.locked);
        } catch (e) {
            // Older shells may not have these; treat as unlocked.
        }

        try {
            const monitor = global.backend.get_core_idle_monitor();
            info.idle_ms = Number(monitor.get_idletime());
        } catch (e) {
            info.idle_ms = 0;
        }

        const win = global.display.focus_window;
        if (win && !info.locked) {
            info.wm_class = win.get_wm_class() ?? '';
            const app = Shell.WindowTracker.get_default().get_window_app(win);
            const appId = app?.get_id() ?? '';
            if (appId && !appId.startsWith('window:')) {
                info.app_id = appId;
                info.app_name = app.get_name() ?? appId;
            } else if (info.wm_class) {
                // The shell couldn't match the window to an installed app.
                info.app_id = `wm:${info.wm_class.toLowerCase()}`;
                info.app_name = info.wm_class;
            }
        }

        return JSON.stringify(info);
    }
}

export default class LinuxTimeTrackerExtension extends Extension {
    enable() {
        this._service = new TimeTrackerService();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(INTERFACE_XML, this._service);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        this._dbus?.unexport();
        this._dbus = null;
        this._service = null;
    }
}
