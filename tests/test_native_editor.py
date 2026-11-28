import threading
from touchmusic.native_editor import editor_position, EditorCloseEvent


def test_native_caption_is_moved_inside_primary_and_negative_monitor_work_areas():
    assert editor_position([-8, -31, 838, 606], [0, 0, 1920, 1040]) == (537, 201)
    assert editor_position([-1928, -31, -1082, 606], [-1920, 0, 0, 1040]) == (-1383, 201)


def test_valid_position_is_preserved_and_oversized_editor_keeps_accessible_title_bar():
    assert editor_position([30, 40, 800, 700], [0, 0, 1920, 1040]) == (30, 40)
    assert editor_position([-8, -31, 3000, 1800], [0, 0, 1920, 1040]) == (0, 0)


def test_positioning_waits_for_window_then_never_fights_user_dragging():
    event = threading.Event()
    calls = []
    def position(title):
        calls.append(title)
        return None if len(calls) == 1 else {'after': [10, 10, 100, 100]}
    proxy = EditorCloseEvent(event, 'TouchMusic | Fixture', position)
    assert not proxy.is_set() and not proxy.is_set() and not proxy.is_set()
    assert len(calls) == 2
    event.set()
    assert proxy.is_set() and len(calls) == 2


def test_closed_editor_skips_positioning_and_failed_positioning_keeps_close_control():
    event = threading.Event()
    def fail(title):
        raise OSError('fixture placement error')
    proxy = EditorCloseEvent(event, 'Fixture', fail)
    assert not proxy.is_set() and 'position_error' in proxy.placement
    event.set()
    assert proxy.is_set()
