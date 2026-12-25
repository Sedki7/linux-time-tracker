// Linux Time Tracker companion extension for GNOME 40 to 44 (Ubuntu 22.04).
// Same D-Bus interface as the GNOME 45+ version in ../../gnome-extension.
/* exported init */

const {Gio, Meta, Shell} = imports.gi;
const Main = imports.ui.main;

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
        const info = {app_id: '', app_name: '', wm_class: '', idle_ms: 0, locked: false};

        try {
            info.locked = Boolean(Main.sessionMode && Main.sessionMode.isLocked) ||
                Boolean(Main.screenShield && Main.screenShield.locked);
        } catch (e) {
            info.locked = false;
        }

        try {
            const monitor = global.backend && global.backend.get_core_idle_monitor
                ? global.backend.get_core_idle_monitor()
                : Meta.IdleMonitor.get_core();
            info.idle_ms = Number(monitor.get_idletime());
        } catch (e) {
            info.idle_ms = 0;
        }

        const win = global.display.focus_window;
        if (win && !info.locked) {
            info.wm_class = win.get_wm_class() || '';
            const app = Shell.WindowTracker.get_default().get_window_app(win);
            const appId = app ? app.get_id() || '' : '';
            if (appId && !appId.startsWith('window:')) {
                info.app_id = appId;
                info.app_name = app.get_name() || appId;
            } else if (info.wm_class) {
                info.app_id = `wm:${info.wm_class.toLowerCase()}`;
                info.app_name = info.wm_class;
            }
        }

        return JSON.stringify(info);
    }
}

class Extension {
    enable() {
        this._service = new TimeTrackerService();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(INTERFACE_XML, this._service);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        if (this._dbus)
            this._dbus.unexport();
        this._dbus = null;
        this._service = null;
    }
}

function init() {
    return new Extension();
}
