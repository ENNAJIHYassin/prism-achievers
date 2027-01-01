# SPDX-License-Identifier: GPL-3.0-or-later
import socket
import sys
import threading
import time
import unittest
from unittest import mock

from prism.app import elevation


class OpenTarget(unittest.TestCase):
    def test_elevated_opens_through_explorer(self):
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(elevation, "is_elevated", return_value=True), \
                mock.patch.object(elevation.subprocess, "Popen") as popen:
            elevation.open_target("https://prismachievers.com/link?code=X")
        popen.assert_called_once_with(["explorer.exe", "https://prismachievers.com/link?code=X"])

    def test_not_elevated_opens_in_the_browser(self):
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(elevation, "is_elevated", return_value=False), \
                mock.patch("webbrowser.open") as wb:
            elevation.open_target("https://prismachievers.com/account")
        wb.assert_called_once_with("https://prismachievers.com/account")


class QuitRequest(unittest.TestCase):
    def test_quit_through_the_single_instance_socket(self):
        from prism.app import tray as app
        port = self._free_port()
        with mock.patch.object(app, "SINGLE_INSTANCE_PORT", port):
            lock = app.single_instance()
            done = threading.Event()
            def quit_app():
                lock.close()                 # the real app exits, freeing the port
                done.set()
            app.serve_quit_requests(lock, quit_app)
            self.assertEqual(app.request_quit(timeout=5), 0)
            self.assertTrue(done.wait(5))                              # (set just after the port is freed)
            self.assertEqual(app.request_quit(timeout=1), 0)          # nothing running: nothing to do

    def test_other_connections_are_ignored(self):
        from prism.app import tray as app
        port = self._free_port()
        with mock.patch.object(app, "SINGLE_INSTANCE_PORT", port):
            lock = app.single_instance()
            quit_app = mock.Mock()
            app.serve_quit_requests(lock, quit_app)
            with socket.create_connection(("127.0.0.1", port)) as c:
                c.sendall(b"hello")
            time.sleep(0.3)
            quit_app.assert_not_called()
            lock.close()

    @staticmethod
    def _free_port():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        return p


class Commands(unittest.TestCase):
    def test_installer_commands(self):
        from prism.app import tray as app
        with mock.patch.object(app.elevation, "unregister_task", return_value=0) as un:
            self.assertEqual(app.main(["--unregister-task"]), 0)
        un.assert_called_once()
        with mock.patch.object(app.elevation, "task_exists", return_value=False):
            self.assertEqual(app.main(["--task-ok"]), 1)

    def test_never_registers_an_administrator_task(self):
        """Gone for safety: the app's folder is writable by the user, so an elevated task starting it
        would hand administrator rights to whatever replaced it."""
        self.assertFalse(hasattr(app_module(), "elevation") and hasattr(app_module().elevation, "register_task"))
        self.assertFalse(hasattr(app_module().elevation, "handoff"))


def app_module():
    from prism.app import tray as app
    return app


if __name__ == "__main__":
    unittest.main()
