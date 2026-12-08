from __future__ import annotations

import socket
from contextlib import closing

from app_support.threading_utils import wait_until

from fun_time.origenerator_loading import LoadingFeed


def _said_to(feed: LoadingFeed, text: str) -> None:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sender:
        sender.sendto(text.encode("utf-8"), ("127.0.0.1", feed.port))


def test_what_origenerator_says_reaches_whoever_follows_the_feed():
    feed = LoadingFeed()
    heard: list[str] = []
    feed.follow(heard.append)

    _said_to(feed, "a panel")

    wait_until(lambda: heard == ["a panel"])
    feed.stop()


def test_a_follower_that_comes_later_is_handed_the_latest_panel_at_once():
    feed = LoadingFeed()
    feed.follow(lambda _said: None)
    _said_to(feed, "an early panel")
    _said_to(feed, "the latest panel")
    wait_until(lambda: feed.latest == "the latest panel")
    heard: list[str] = []

    feed.follow(heard.append)

    assert heard == ["the latest panel"]
    feed.stop()


def test_a_follower_let_go_hears_nothing_more():
    feed = LoadingFeed()
    heard: list[str] = []
    feed.follow(heard.append)
    feed.let_go(heard.append)

    _said_to(feed, "a panel")

    wait_until(lambda: feed.latest == "a panel")
    assert heard == []
    feed.stop()


def test_what_origenerator_says_before_anyone_follows_waits_for_the_first_follower():
    feed = LoadingFeed()
    _said_to(feed, "an early panel")
    _said_to(feed, "the latest panel")
    heard: list[str] = []

    feed.follow(heard.append)

    wait_until(lambda: heard[-1:] == ["the latest panel"])
    feed.stop()
