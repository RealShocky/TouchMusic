import sys


def main():
    import argparse
    import traceback
    from .runtime import VERSION
    parser = argparse.ArgumentParser(description='TouchMusic live vocal and gesture instrument')
    parser.add_argument('--version', action='version', version='TouchMusic ' + VERSION)
    parser.add_argument('--load-engine', action='store_true', help='load the singing engine when the window opens')
    parser.add_argument('--setup-ai', action='store_true', help='install the optional singing engine and pinned upstream source')
    parser.add_argument('--cpu', action='store_true', help='use CPU wheels for --setup-ai')
    parser.add_argument('--offline', action='store_true', help='use cached plugins and singing models without network downloads')
    args = parser.parse_args()
    if args.setup_ai:
        from .setup_runtime import setup_ai
        setup_ai(cpu=args.cpu)
        return
    from .library import DATA
    import os
    if args.offline:
        os.environ['TOUCHMUSIC_OFFLINE'] = '1'
    from .model_files import configure_offline
    configure_offline()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    app = QApplication(sys.argv)
    app.setApplicationName('TouchMusic')
    from .instance import SingleInstance
    instance = SingleInstance(DATA, app)
    if not instance.acquire():
        return
    app.aboutToQuit.connect(instance.close)
    from .logging_setup import SessionLog
    from PySide6.QtCore import qInstallMessageHandler
    logs = SessionLog(DATA)
    previous_qt_handler = qInstallMessageHandler(logs.qt_message)
    clean = False
    try:
        from .ui import MainWindow
        window = MainWindow()
        instance.set_window(window)
        window.show()
        if args.offline:
            window.statusBar().showMessage('Offline launch: using cached plugins and singing models. Your normal desktop shortcut supports online setup.')
        if logs.previous_unclean:
            window.notice.setText('The previous session ended unexpectedly. Open Tools > Logs and crash reports for details.')
        logs.logger.info('window_initialized', extra={'details': {'offline': args.offline}})
        if args.load_engine:
            QTimer.singleShot(0, window.load_model)
        code = app.exec()
        clean = code == 0
    except Exception:
        logs.logger.exception('application_failure')
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, 'TouchMusic could not start', f'See {logs.path} for details.')
        raise
    finally:
        qInstallMessageHandler(previous_qt_handler)
        logs.close(clean=clean)
        instance.close()
    sys.exit(code)


if __name__ == '__main__':
    main()
