from __future__ import annotations

from app_support.work_on_this import WorkOnThis
from shared_ui.testing import alert_shown

from fun_time.error_window import show_fun_time_error
from fun_time.project_paths import PROJECT_DIR
from fun_time_vr import app


def test_fun_times_error_window_offers_work_on_this_in_fun_times_checkout():
    with alert_shown() as shown:
        show_fun_time_error("Video one closed itself.")

    assert shown.call_args.args[1] == "Video one closed itself."
    assert shown.call_args.kwargs["work_on_this"] == WorkOnThis("Fun Time", PROJECT_DIR)


def test_the_headsets_error_window_offers_work_on_this_in_fun_times_checkout():
    with alert_shown() as shown:
        app._say_why_the_headset_never_lit_up("The headset never lit up.", work_on_this=True)

    assert shown.call_args.kwargs["work_on_this"] == WorkOnThis("Fun Time", PROJECT_DIR)


def test_a_headset_window_asking_the_user_to_act_offers_no_work_on_this():
    with alert_shown() as shown:
        app._say_why_the_headset_never_lit_up("Power the headset on.", work_on_this=False)

    assert shown.call_args.kwargs["work_on_this"] is None
