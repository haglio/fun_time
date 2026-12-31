"""Vulture whitelist: false positives that are not dead code.

Each entry tells vulture the name is used, suppressing the report.  Vulture
matches by bare name, so an entry that suppresses nothing keeps covering
whatever is given that name next: the family's dead-code gate asserts every entry
here still answers a report, and an entry may only be added with the reason it
answers one.
"""
from __future__ import annotations

# --- Called by a framework, not by us ---
_.do_GET  # http.server dispatches by getattr
_.set_showing  # the Funestra (funestra) tells each User whether it has the window
_.own_frame  # the Funestra asks the User in front for the frame it brings
_.hide  # the Funestra takes a User's own frame down off the headset's surface
_.pick  # the Funestra hands them the projection picked off the list
_.set_bar  # the Funestra hands them the angle the Angle bar is set to
_.leaveEvent  # Qt calls it when the pointer leaves the dashboard bar
_.mousePressEvent  # Qt calls it when the dashboard bar is pressed
_.mouseMoveEvent  # Qt calls it as the pointer moves over the dashboard bar
_.closeEvent  # Qt calls it when the Dashboard is closed
_.format  # logging asks the formatter event_log.py gives it for each line
_.show  # the Genau engine (funestra) hands the headset's surface each frame it decodes
_.handles  # the registry and expectation tests ask it whether a command is answered
_.downloaded_set_number_of  # main_funestra.library tells the videos of one downloaded set apart with it
_.ERROR_CHECKING  # PyOpenGL reads it once, when OpenGL.GL is first imported
_.tick  # the Funestra (funestra) ticks main_funestra's Kino each pass
_.close  # the Funestra (funestra) closes main_funestra's Kino with the window
_.optionxform  # ConfigParser hook, set to keep key case

# --- Win32 struct fields written for an API call, never read back ---
_.cbSize
dwSize  # PROCESSENTRY32, for Toolhelp32

# --- Read from a sibling package, which is a scan of its own ---
tell_origenerator_it_went  # main_funestra.library_flicks tells Origenerator where a trashed flick went
format_pressed_command  # fun_time_vr.funestras stamps each headset press with it
_.raise_it  # fun_time.session_ending's closing screen asks the headset's painter to start
_.still_up  # fun_time.session_ending's closing screen waits while the headset can still paint
_.take_it_down  # fun_time.session_ending's closing screen hands the headset's painter its end
_.end_the_children  # fun_time.session_ending ends the headset's children with it
_.stop_the_keys  # fun_time.session_ending stops the headset's hotkey script with it
_.last_of_all  # fun_time.session_ending lets the headset release its runtime with it
_.origenerator_stays_open  # fun_time.session_ending asks the headset whether Origenerator outlives it
from_channel  # satellite.contract; fun_time_vr's Funestra and the sequencer
from_manifest  # main_funestra.contract; fun_time_vr's Funestras
top_block  # main_funestra.kino; funestra's Funestra heads its HUD with it
# fun_time.arrivals asks each of these of main_funestra.library_flicks' lineup before it
# hands them what arrived.
_.in_latest
_.plays_its_own_list
_.lets_through
_.put_up_next
to_argv  # main_funestra.contract; the session's Main Funestra launcher
compositor_layers  # fun_time_vr/orchestrator.py
process_running  # win32_process; fun_time_vr's shutdown asks it whether the VR runtime is up
set_the_icon_alt_tab_draws  # win32; fun_time_vr.gl_contexts gives the headset's window its icon
GalleryFlips  # main_funestra.library_flicks hands it to Genau as where an AI flick's flip is kept
# funestra's Genau asks each of these of main_funestra.library_flicks, its FlickSource.
_.flips
_.opening
_.listed
_.name_of
_.trash
_.went
_.up_next
_.keeps  # funestra's FlickFlip asks GalleryFlips whether it keeps a flick's flip
_.is_flipped  # funestra's FlickFlip asks GalleryFlips whether a flick it keeps is flipped
_.full_video_of  # main_funestra's clip jumps step from a cut to the full video the gallery links it to
# funestra's Funestra asks these of fun_time_vr.surfaces.LatestFrame, its UsersFrames.
_.get_ready
_.has_ready
fills_height

# --- Read from outside vulture's scan ---
settle  # MainListBuilds; test_vr_control_parity drains a dispatch before reading it
get_process_image_name  # the integration reap, to tell a leftover app from pytest

PROJECT_VR_ICON  # project_paths; read by fun_time_vr, a scan of its own
draw_nothing_at_all  # win32; the VR session's window asks for it too
# The headset hold's channel: written by fun_time_vr's orchestrator and read by
# its Funestra, each a scan of its own.
hold_the_headset
headset_hold_asked
headset_hold_stops_the_runtime
report_the_headset_held
headset_is_held
CANCEL_OPENING_FUN_TIME_VR  # overlay_progress; the VR orchestrator's launch loading screen says it
CANCEL_CLOSING_FUN_TIME_VR  # overlay_progress; the VR orchestrator's closing screen says it

