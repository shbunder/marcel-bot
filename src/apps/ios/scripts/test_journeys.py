"""Tests for journeys.py, without a simulator or a backend: the screens come from the stand-in phone of test_hands.py,
and the backend is a stand-in too. The gate is tested with real sockets on this machine. Run with
`make -C src/apps/ios test-scripts`."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import hands
import journeys
from test_hands import ALERT, UDID, WELCOME, OwnSimulator, Phone, node


def screen(*children):
    return [node("Application", "Marcel", children=list(children))]


def button(label, x=201, y=400):
    return node("Button", label, frame=(x - 50, y - 20, 100, 40))


def text(label, y=400):
    return node("StaticText", label, frame=(20, y - 10, 362, 20))


def taps(phone):
    return [command[2:6] for command in phone.actions() if command[:2] == ["axe", "tap"]]


class FakeGate:
    def __init__(self):
        self.port = 50123
        self.is_open = True
        self.keeps_answers = False

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False


class FakeBackend:
    def __init__(self):
        self.gate = FakeGate()
        self.pairing_link = "http://127.0.0.1:50123/pair#code"
        self.stopped = False
        self.notes = []

    def add_note(self, words):
        self.notes.append(words)

    def stop(self):
        self.stopped = True


class Steps(OwnSimulator):
    def setUp(self):
        super().setUp()
        os.environ["SIM"] = UDID

    def phone_and_tester(self, *screens):
        phone = Phone(*screens)
        self.backend = FakeBackend()
        self.backend_options = []

        def new_backend(*options):
            self.backend_options.append(options)
            return self.backend

        return phone, journeys.Tester(hands.Phone(phone.run, phone.sleep), new_backend)


class Tapping(Steps):
    def test_waits_until_what_it_taps_stands_still(self):
        sliding = [screen(button("Settings", y=y)) for y in (800, 600, 500, 500)]
        phone, tester = self.phone_and_tester(*sliding)
        tester.tap("Settings")
        self.assertEqual(taps(phone), [["-x", "201", "-y", "500"]])

    def test_twice_taps_the_same_spot_twice_once_it_stands_still(self):
        """MAR-10: an impatient finger on the card's yes."""
        sliding = [screen(button("Send, yes", y=y)) for y in (600, 500, 500)]
        phone, tester = self.phone_and_tester(*sliding)
        tester.tap_twice("Send, yes")
        self.assertEqual(taps(phone), [["-x", "201", "-y", "500"]] * 2)

    def test_fails_with_the_screen_when_it_never_comes(self):
        phone, tester = self.phone_and_tester(WELCOME)
        with self.assertRaises(journeys.Failed) as failed:
            tester.tap("Connect", timeout=1)
        self.assertIn('Nothing to tap called "Connect"', str(failed.exception))
        self.assertIn('Button "Paste the link"', str(failed.exception))
        self.assertEqual(taps(phone), [])

    def test_says_no_to_notifications_and_goes_on(self):
        phone, tester = self.phone_and_tester(ALERT, WELCOME)
        tester.tap("Paste the link")
        self.assertEqual(taps(phone), [["-x", "120", "-y", "522"], ["-x", "201", "-y", "426"]])

    def test_the_first_that_starts_with_some_words_and_tells_the_rest(self):
        others = screen(button("Take the duck", x=100), button("Take the axolotl", x=300))
        phone, tester = self.phone_and_tester(others)
        self.assertEqual(tester.tap_first("Take the "), "duck")
        self.assertEqual(taps(phone), [["-x", "100", "-y", "400"]])

    def test_the_animal_shown_is_the_one_in_words_not_the_button_that_takes_it(self):
        _, tester = self.phone_and_tester(screen(text("A golden lion with a bandana"), button("Take the duck")))
        tester.see_animal("lion")
        with self.assertRaises(journeys.Failed) as failed:
            tester.see_animal("duck")
        self.assertIn("duck", str(failed.exception))

    def test_an_animal_with_an_is_seen_too(self):
        _, tester = self.phone_and_tester(screen(text("An orange tiger with a bow")))
        tester.see_animal("tiger")

    def test_the_avatar_is_the_button_with_the_name_not_the_app_around_it(self):
        chat = screen(node("Group", "Marcel"), button("Marcel, out of reach", y=110), text("Look and name"))
        phone, tester = self.phone_and_tester(chat)
        tester.open_your_marcel()
        self.assertEqual(taps(phone), [["-x", "201", "-y", "110"]])


class TheNotificationQuestion(Steps):
    """iOS asks whether the app may send notifications at a moment of its own. Every look at the screen answers it
    with no first: a check that read the screen without looking for it once saw only the question."""

    def test_every_read_of_the_screen_answers_it_and_reads_what_is_under_it(self):
        phone, tester = self.phone_and_tester(ALERT, WELCOME)
        elements, _ = tester.screen()
        self.assertEqual(taps(phone), [["-x", "120", "-y", "522"]], "Don't Allow was tapped")
        self.assertTrue(any(element.label == "Welcome to Marcel" for element in elements))

    def test_a_screen_without_the_question_is_read_as_it_is(self):
        phone, tester = self.phone_and_tester(WELCOME)
        elements, _ = tester.screen()
        self.assertEqual(taps(phone), [])
        self.assertTrue(elements)

    def test_what_must_not_be_on_screen_is_looked_for_under_the_question(self):
        phone, tester = self.phone_and_tester(ALERT, WELCOME)
        with self.assertRaisesRegex(journeys.Failed, "is on screen and should not be"):
            tester.not_see("Welcome to Marcel")
        self.assertEqual(len(taps(phone)), 1)

    def test_what_is_on_screen_once_is_counted_under_the_question(self):
        phone, tester = self.phone_and_tester(ALERT, screen(text("You said: Hello", y=300), text("Heard 1.", y=400)))
        tester.see_once_above("You said: Hello", "Heard 1.")
        self.assertEqual(len(taps(phone)), 1)

    def test_a_question_that_does_not_go_away_does_not_hold_the_journey_for_ever(self):
        phone, tester = self.phone_and_tester(ALERT)
        elements, _ = tester.screen()
        self.assertEqual(len(taps(phone)), journeys.ASKED_AGAIN, "it is answered a few times, then read as it is")
        self.assertTrue(any("Notifications" in element.label for element in elements))


class Unreadable(Phone):
    """A phone whose screen cannot be read the first time, as when AXe looks while the app is still opening."""

    def __init__(self, *screens):
        super().__init__(*screens)
        self.unread = 1

    def run(self, command):
        if command[:2] == ["axe", "describe-ui"] and self.unread:
            self.unread -= 1
            raise journeys.Failed("axe describe-ui failed: Error: No translation object returned for simulator.")
        return super().run(command)


class Seeing(Steps):
    def test_a_screen_that_cannot_be_read_yet_is_looked_at_again(self):
        phone = Unreadable(screen(text("Heard 1. Last: Hello")))
        tester = journeys.Tester(hands.Phone(phone.run, phone.sleep), FakeBackend)
        self.assertEqual(tester.see("Heard 1.").label, "Heard 1. Last: Hello")

    def test_a_screen_that_never_can_be_read_fails_with_why(self):
        phone = Unreadable(WELCOME)
        phone.unread = 1000
        tester = journeys.Tester(hands.Phone(phone.run, phone.sleep), FakeBackend)
        with self.assertRaises(journeys.Failed) as failed:
            tester.see("Heard 1.", timeout=1)
        self.assertIn("No translation object", str(failed.exception))

    def test_waits_for_the_words(self):
        _, tester = self.phone_and_tester(WELCOME, screen(text("Heard 1. Last: Hello")))
        self.assertEqual(tester.see("Heard 1.").label, "Heard 1. Last: Hello")

    def test_fails_when_they_never_come(self):
        _, tester = self.phone_and_tester(WELCOME)
        with self.assertRaises(journeys.Failed) as failed:
            tester.see("Heard 1.", timeout=1)
        self.assertIn('"Heard 1." is not on screen after 1 s', str(failed.exception))

    def test_not_seeing_fails_when_the_words_are_there(self):
        _, tester = self.phone_and_tester(WELCOME)
        tester.not_see("Message to")
        with self.assertRaises(journeys.Failed):
            tester.not_see("Paste the link")

    def test_waits_until_the_words_are_gone(self):
        _, tester = self.phone_and_tester(screen(text("out of reach")), screen(text("out of reach")), screen())
        tester.gone("out of reach")
        self.assertEqual(tester.phone.screen()[0], [])

    def test_fails_when_the_words_stay(self):
        _, tester = self.phone_and_tester(screen(text("out of reach")))
        with self.assertRaises(journeys.Failed) as failed:
            tester.gone("out of reach", timeout=1)
        self.assertIn('"out of reach" is still on screen after 1 s', str(failed.exception))

    def test_once_above_fails_for_twice_never_under_or_without_the_other(self):
        asked, again, answer = text("Think", y=300), text("Think", y=500), text("Heard 2.", y=400)
        _, tester = self.phone_and_tester(screen(asked, answer))
        tester.see_once_above("Think", "Heard 2.")
        for shown, why in (
            ((asked, answer, again), "2 times"), ((answer,), "0 times"), ((again, answer), "not stand above"),
            ((asked,), "not stand above"),
        ):
            _, tester = self.phone_and_tester(screen(*shown))
            with self.assertRaises(journeys.Failed) as failed:
                tester.see_once_above("Think", "Heard 2.")
            self.assertIn(why, str(failed.exception))

    def test_buttons_in_the_sheets_corners_share_their_centre_and_the_title_stands_in_the_middle(self):
        def sheet(back, title, close):
            return screen(node("Group", "dismiss popup"), node("Group", frame=(8, 150, 386, 716), children=[
                node("Button", "Back", frame=back), node("Heading", title[0], frame=title[1]),
                node("Button", "Close", frame=close)]))
        right = sheet((27, 169, 35, 35), ("Side chats", (161, 176, 80, 20)), (340, 169, 35, 35))
        _, tester = self.phone_and_tester(right)
        tester.round_in_the_corners("Side chats", left="Back", right="Close")
        for wrong, why in (
            (sheet((27, 169, 35, 35), ("Side chats", (40, 176, 80, 20)), (340, 169, 35, 35)), "not in the middle"),
            (sheet((27, 180, 35, 35), ("Side chats", (161, 176, 80, 20)), (340, 169, 35, 35)), '"Back" is 30 from'),
            (sheet((27, 169, 35, 35), ("Side chats", (161, 176, 80, 20)), (344, 169, 35, 44)), '"Close" is not round'),
        ):
            _, tester = self.phone_and_tester(wrong)
            with self.assertRaises(journeys.Failed) as failed:
                tester.round_in_the_corners("Side chats", left="Back", right="Close", timeout=0)
            self.assertIn(why, str(failed.exception))

    def test_scrolls_up_until_the_words_are_below_the_avatar(self):
        behind_the_avatar = screen(text("You said: Note number 1", y=100))
        in_sight = screen(text("You said: Note number 1", y=300))
        phone, tester = self.phone_and_tester(screen(), behind_the_avatar, in_sight)
        tester.scroll_up_to("You said: Note number 1")
        swipes = [command for command in phone.actions() if command[:2] == ["axe", "swipe"]]
        self.assertEqual(len(swipes), 2)
        self.assertLess(int(swipes[0][swipes[0].index("--start-y") + 1]), int(swipes[0][swipes[0].index("--end-y") + 1]))

    def test_out_of_sight_fails_only_for_words_between_the_avatar_and_the_bottom(self):
        for y, in_sight in ((100, False), (300, True), (900, False)):
            _, tester = self.phone_and_tester(screen(text("The very first note", y=y)))
            if in_sight:
                with self.assertRaises(journeys.Failed):
                    tester.out_of_sight("The very first note")
            else:
                tester.out_of_sight("The very first note")

    def test_in_sight_is_the_opposite(self):
        for y, in_sight in ((100, False), (300, True), (900, False)):
            _, tester = self.phone_and_tester(screen(text("The very first note", y=y)))
            if in_sight:
                tester.in_sight("The very first note")
            else:
                with self.assertRaises(journeys.Failed):
                    tester.in_sight("The very first note")

    def test_scrolling_gives_up(self):
        _, tester = self.phone_and_tester(screen())
        with self.assertRaises(journeys.Failed):
            tester.scroll_up_to("Note number 1", tries=3)

    def test_scrolls_down_a_long_page_until_what_is_to_be_tapped_is_in_sight(self):
        """A long page of settings: what is further down is listed by the simulator at a place below the screen,
        where a tap is refused ("The point is outside the 402x874 screen")."""
        below = screen(text("Whether Marcel may search the web", y=1400))
        nearly = screen(text("Whether Marcel may search the web", y=860))
        in_sight = screen(text("Whether Marcel may search the web", y=520))
        phone, tester = self.phone_and_tester(below, nearly, in_sight)
        tester.scroll_down_to("Whether Marcel may search the web")
        swipes = [command for command in phone.actions() if command[:2] == ["axe", "swipe"]]
        self.assertEqual(len(swipes), 2, "also past the bottom edge, where a finger does not reach")
        # A finger that moves up brings what is further down.
        self.assertGreater(int(swipes[0][swipes[0].index("--start-y") + 1]), int(swipes[0][swipes[0].index("--end-y") + 1]))

    def test_a_swipe_the_tool_stopped_is_left_to_the_next_look_at_the_screen(self):
        """The touch tool sometimes says "Input stopped. Some input may have been sent". While scrolling to something
        that does not matter: the screen is read again before every swipe, so one that half happened or did not
        happen is seen for what it did. Any other failure of a swipe still stops the journey."""
        below = screen(text("Whether Marcel may search the web", y=1400))
        in_sight = screen(text("Whether Marcel may search the web", y=520))
        phone = Phone(below, below, in_sight)
        stopped = []

        def run(command):
            if command[:2] == ["axe", "swipe"] and not stopped:
                stopped.append(command)
                raise journeys.Failed("axe swipe failed: Error: Input stopped. Some input may have been sent; it was "
                                      "not repeated. Read the screen before trying again.")
            return phone.run(command)

        tester = journeys.Tester(hands.Phone(run, phone.sleep), lambda *options: FakeBackend())
        tester.scroll_down_to("Whether Marcel may search the web")
        self.assertEqual(len(stopped), 1)

        def broken(command):
            if command[:2] == ["axe", "swipe"]:
                raise journeys.Failed("axe swipe failed: Error: No simulator.")
            return Phone(below).run(command)

        with self.assertRaisesRegex(journeys.Failed, "No simulator"):
            journeys.Tester(hands.Phone(broken, phone.sleep), lambda *options: FakeBackend()).scroll_down_to("x")

    def test_scrolling_down_gives_up_too(self):
        _, tester = self.phone_and_tester(screen())
        with self.assertRaisesRegex(journeys.Failed, "did not come into sight after scrolling down 3 times"):
            tester.scroll_down_to("Whether Marcel may search the web", tries=3)


class TheApp(Steps):
    def test_a_fresh_install_removes_it_first_and_starts_it_unlocked_with_its_place_switch_on(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.fresh_install("-MarcelPairingLink", "http://x/pair#c")
        self.assertEqual(
            phone.actions(),
            [
                ["xcrun", "simctl", "uninstall", UDID, hands.BUNDLE_ID],
                ["xcrun", "simctl", "install", UDID, hands.APP],
                # "Say where this phone is" turned on, before the app first opens.
                ["xcrun", "simctl", "spawn", UDID, "defaults", "write", hands.BUNDLE_ID, "MarcelSaysWhereItIs",
                 "-bool", "YES"],
                ["xcrun", "simctl", "launch", UDID, hands.BUNDLE_ID, "-MarcelNoLock", "-MarcelPairingLink",
                 "http://x/pair#c"],
            ],
        )

    def test_copying_puts_the_words_on_the_simulators_clipboard_as_they_are(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.copy("Tap Paste: https://x/pair#c 'quoted'")
        self.assertEqual(
            phone.actions(),
            [["sh", "-c", f"printf %s 'Tap Paste: https://x/pair#c '\"'\"'quoted'\"'\"'' | xcrun simctl pbcopy {UDID}"]],
        )

    def test_a_restart_keeps_it_installed(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.restart()
        self.assertEqual(
            phone.actions(),
            [["xcrun", "simctl", "launch", "--terminate-running-process", UDID, hands.BUNDLE_ID, "-MarcelNoLock"]],
        )

    def test_going_home_waits_until_the_home_screen_is_there(self):
        leaving = screen(button("Marcel", y=110))
        phone, tester = self.phone_and_tester(leaving, screen(node("Group", "Dock")))
        tester.go_home()
        self.assertEqual(phone.actions(), [["axe", "button", "home", "--udid", UDID]])
        looks = [command for command in phone.commands if command[:2] == ["axe", "describe-ui"]]
        self.assertEqual(len(looks), 2)

    def test_opens_from_the_home_screen_with_the_icon_in_sight(self):
        elsewhere = node("Button", hands.APP_NAME, frame=(0, 0, 0, 0))
        phone, tester = self.phone_and_tester(screen(elsewhere, button(hands.APP_NAME, x=247, y=233)))
        tester.tap_the_icon()
        self.assertEqual(taps(phone), [["-x", "247", "-y", "233"]])

    def test_the_icon_it_taps_is_the_test_marcels_own_and_no_other_marcels(self):
        """Another Marcel may be on the same simulator: the real one, or the earlier app, called plain "Marcel"."""
        self.assertEqual(hands.APP_NAME, "Marcel Bot Test")
        others = [button("Marcel", x=80, y=233), button("Marcel Bot", x=160, y=233)]
        phone, tester = self.phone_and_tester(screen(*others, button(hands.APP_NAME, x=247, y=233)))
        tester.tap_the_icon()
        self.assertEqual(taps(phone), [["-x", "247", "-y", "233"]])
        _, alone = self.phone_and_tester(screen(*others))
        with self.assertRaises(journeys.Failed) as failed:
            alone.tap_the_icon()
        self.assertIn("the icon of Marcel Bot Test", str(failed.exception))

    def test_out_of_reach_closes_the_gate_and_back_opens_it(self):
        _, tester = self.phone_and_tester(WELCOME)
        tester.start_backend()
        tester.out_of_reach()
        self.assertFalse(self.backend.gate.is_open)
        tester.back_in_reach()
        self.assertTrue(self.backend.gate.is_open)

    def test_unheard_keeps_the_answers_back_until_heard_again(self):
        _, tester = self.phone_and_tester(WELCOME)
        tester.start_backend()
        tester.unheard()
        self.assertTrue(self.backend.gate.keeps_answers)
        self.assertTrue(self.backend.gate.is_open)
        tester.heard_again()
        self.assertFalse(self.backend.gate.keeps_answers)


class TheGate(unittest.TestCase):
    def setUp(self):
        self.backend = socket.create_server((journeys.HOST, 0))
        threading.Thread(target=self.echo, daemon=True).start()
        self.gate = journeys.Gate(self.backend.getsockname()[1])
        self.addCleanup(self.gate.close)
        self.addCleanup(self.backend.close)

    def echo(self):
        while True:
            try:
                connection, _ = self.backend.accept()
            except OSError:
                return
            threading.Thread(target=journeys.pump, args=(connection, connection), daemon=True).start()

    def say(self, words):
        with socket.create_connection((journeys.HOST, self.gate.port), timeout=5) as app:
            app.sendall(words)
            return app.recv(100)

    def test_open_passes_everything_on_both_ways(self):
        self.gate.open()
        self.assertEqual(self.say(b"hello"), b"hello")

    def test_keeping_answers_back_still_passes_on_what_the_app_says(self):
        self.gate.open()
        self.gate.keeps_answers = True
        app = socket.create_connection((journeys.HOST, self.gate.port), timeout=0.5)
        self.addCleanup(app.close)
        app.sendall(b"one")
        with self.assertRaises(TimeoutError):
            app.recv(100)
        self.gate.keeps_answers = False
        app.sendall(b"two")
        self.assertEqual(app.recv(100), b"two")

    def test_closed_nothing_answers(self):
        self.gate.open()
        self.gate.close()
        with self.assertRaises(ConnectionRefusedError):
            self.say(b"hello")

    def test_closing_cuts_a_connection_that_is_open(self):
        self.gate.open()
        app = socket.create_connection((journeys.HOST, self.gate.port), timeout=5)
        self.addCleanup(app.close)
        app.sendall(b"one")
        self.assertEqual(app.recv(100), b"one")
        self.gate.close()
        self.assertEqual(app.recv(100), b"")

    def test_opens_again_on_the_same_port(self):
        self.gate.open()
        port = self.gate.port
        self.gate.close()
        self.gate.open()
        self.assertEqual(self.gate.port, port)
        self.assertEqual(self.say(b"again"), b"again")

    def test_the_pairing_link_goes_through_the_gate(self):
        self.assertEqual(
            journeys.through("http://127.0.0.1:7466/pair#abc:def", 50123), "http://127.0.0.1:50123/pair#abc:def"
        )


class InterruptedWhileStopping(FakeBackend):
    """A backend that gets Ctrl-C the first time it is being stopped, before it has stopped."""

    def __init__(self):
        super().__init__()
        self.tries = 0

    def stop(self):
        self.tries += 1
        if self.tries == 1:
            os.kill(os.getpid(), signal.SIGINT)
        super().stop()


def passing(tester):
    tester.start_backend()


def failing(tester):
    tester.start_backend()
    raise journeys.Failed('"Heard 1." is not on screen after 10 s.')


def stopped_by(*signals):
    """A journey that is stopped from outside halfway, by each of these signals in turn."""

    def play(tester):
        tester.start_backend()
        for number in signals:
            os.kill(os.getpid(), number)
        raise AssertionError("the journey went on after the stop")

    return play


def journey(name, play):
    return journeys.Journey(name, f"The {name} journey", "anywhere", "something", "something", play)


class Runs(OwnSimulator):
    """Runs journeys.main with a stand-in phone and stand-in backends."""

    def setUp(self):
        super().setUp()
        self.pictures = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".test-pictures")
        self.saved_journeys = journeys.JOURNEYS
        self.backends = []
        self.addCleanup(setattr, journeys, "JOURNEYS", self.saved_journeys)

    backend = FakeBackend

    def new_backend(self, *_options):
        self.backends.append(self.backend())
        return self.backends[-1]

    def journeys_on(self, phone, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = journeys.main([*argv, "--pictures", self.pictures], run=phone.run, new_backend=self.new_backend)
        return out.getvalue(), err.getvalue(), code

    def tearDown(self):
        if os.path.isdir(self.pictures):
            for name in os.listdir(self.pictures):
                os.remove(os.path.join(self.pictures, name))
            os.rmdir(self.pictures)
        super().tearDown()


class Running(Runs):
    def test_says_for_each_whether_it_passed_with_a_picture_where_it_failed(self):
        journeys.JOURNEYS = [journey("good", passing), journey("bad", failing)]
        phone = Phone(WELCOME)
        out, _, code = self.journeys_on(phone)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"PASS   1 good +The good journey")
        self.assertRegex(out, r"FAIL   2 bad +The bad journey")
        self.assertIn('"Heard 1." is not on screen', out)
        picture = os.path.join(self.pictures, "02-bad.png")
        self.assertIn(f"Picture: {picture}", out)
        self.assertIn(["xcrun", "simctl", "io", UDID, "screenshot", picture], phone.commands)
        self.assertEqual(sum("screenshot" in command for command in phone.commands), 1)
        self.assertIn("1 of 2 journeys passed.", out)

    def test_all_passing_is_a_success(self):
        journeys.JOURNEYS = [journey("good", passing)]
        out, _, code = self.journeys_on(Phone(WELCOME))
        self.assertEqual(code, 0)
        self.assertIn("1 of 1 journeys passed.", out)

    def test_every_backend_is_stopped_whether_it_passed_or_not(self):
        journeys.JOURNEYS = [journey("good", passing), journey("bad", failing)]
        self.journeys_on(Phone(WELCOME))
        self.assertEqual([backend.stopped for backend in self.backends], [True, True])

    def test_builds_the_app_first_and_shuts_the_simulator_down_at_the_end(self):
        journeys.JOURNEYS = [journey("good", passing)]
        phone = Phone(WELCOME)
        self.journeys_on(phone)
        self.assertEqual(phone.actions()[0][:4], ["make", "--no-print-directory", "-C", hands.IOS])
        self.assertEqual(phone.actions()[-1], ["xcrun", "simctl", "shutdown", UDID])

    def test_the_english_it_looks_for_is_that_of_every_package_also_the_shared_ones(self):
        """The packages both apps share are beside the iPhone app's folder, not in it."""
        texts = journeys.english_texts()
        self.assertGreater(len(texts), 200)
        self.assertTrue(any(text.fullmatch("Back to the conversation") for text in texts))

    def test_the_table_option_prints_the_guides_table_and_starts_nothing(self):
        journeys.JOURNEYS = [journey("good", passing), journey("bad", failing)]
        phone = Phone(WELCOME)
        out, _, code = self.journeys_on(phone, "--table")
        self.assertEqual(code, 0)
        self.assertEqual(out, journeys.table())
        self.assertEqual(out.splitlines()[2][:11], "| 1 | good ")
        self.assertEqual(out.splitlines()[3][:10], "| 2 | bad ")
        self.assertEqual(phone.actions(), [])

    def test_without_the_servers_stand_in_it_says_so_and_builds_nothing(self):
        journeys.JOURNEYS = [journey("good", passing)]
        phone = Phone(WELCOME)
        missing = os.path.join(self.pictures, "no", "stand_in_backend.py")
        err = io.StringIO()
        with mock.patch.object(journeys, "STAND_IN", missing), redirect_stderr(err):
            code = journeys.main(["--pictures", self.pictures], run=phone.run)
        self.assertEqual(code, 1)
        self.assertEqual(err.getvalue(), journeys.NO_STAND_IN)
        self.assertEqual(phone.actions(), [])

    def test_picks_journeys_by_name_or_number(self):
        journeys.JOURNEYS = [journey("one", passing), journey("two", passing), journey("three", passing)]
        out, _, _ = self.journeys_on(Phone(WELCOME), "one", "3")
        self.assertIn("one", out)
        self.assertNotIn("two", out)
        self.assertIn("three", out)

    def test_refuses_a_name_it_does_not_know(self):
        with self.assertRaises(SystemExit) as stopped:
            self.journeys_on(Phone(WELCOME), "nonsense")
        self.assertIn("nonsense", str(stopped.exception))

    def test_never_uses_the_everyday_simulator(self):
        os.environ["MARCEL_SIMULATOR"] = hands.EVERYDAY
        journeys.JOURNEYS = [journey("good", passing)]
        phone = Phone(WELCOME)
        _, err, code = self.journeys_on(phone)
        self.assertEqual(code, 1)
        self.assertIn("simulator of its own", err)
        self.assertEqual(phone.actions(), [])

    def test_uses_a_simulator_of_its_own_when_none_is_named(self):
        os.environ.pop("MARCEL_SIMULATOR")
        self.addCleanup(os.environ.pop, "MARCEL_SIMULATOR", None)
        journeys.JOURNEYS = [journey("good", passing)]
        self.journeys_on(Phone(WELCOME))
        self.assertEqual(os.environ["MARCEL_SIMULATOR"], "Marcel Bot Journeys")


class StoppedHalfway(Runs):
    """Ctrl-C (SIGINT) or a plain kill (SIGTERM) in the middle of a run."""

    def setUp(self):
        super().setUp()
        self.handlers = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
        for number, handler in self.handlers.items():
            self.addCleanup(signal.signal, number, handler)
        # Without this, a SIGTERM that journeys.py does not catch would end the whole test run.
        signal.signal(signal.SIGTERM, signal.default_int_handler)

    def stop_with(self, number, *argv):
        journeys.JOURNEYS = [journey("stopped", stopped_by(number)), journey("next", passing)]
        phone = Phone(WELCOME)
        out, err, code = self.journeys_on(phone, *argv)
        return phone, out, err, code

    def journeys_on(self, phone, *argv):
        try:
            return super().journeys_on(phone, *argv)
        except KeyboardInterrupt:
            self.fail("the stop came out as an error trace")

    def test_stops_the_backend_and_the_simulator_and_plays_no_more(self):
        for number, expected in ((signal.SIGINT, 130), (signal.SIGTERM, 143)):
            with self.subTest(signal=number.name):
                self.backends = []
                phone, out, err, code = self.stop_with(number)
                self.assertEqual([backend.stopped for backend in self.backends], [True])
                self.assertEqual(phone.actions()[-1], ["xcrun", "simctl", "shutdown", UDID])
                self.assertEqual(code, expected)
                self.assertIn("Stopped before the end", err)
                self.assertNotIn("journeys passed", out)

    def test_keep_leaves_the_simulator_running(self):
        phone, _, _, code = self.stop_with(signal.SIGINT, "--keep")
        self.assertEqual([backend.stopped for backend in self.backends], [True])
        self.assertFalse(any("shutdown" in command for command in phone.commands))
        self.assertEqual(code, 130)

    def test_while_the_simulator_starts_it_is_shut_down_too(self):
        phone = Phone(WELCOME)
        self.interrupt(phone, "bootstatus")
        _, _, code = self.journeys_on(phone)
        self.assertEqual(phone.actions()[-1], ["xcrun", "simctl", "shutdown", UDID])
        self.assertEqual(code, 130)

    def test_while_the_app_is_built_the_simulator_is_left_alone(self):
        phone = Phone(WELCOME)
        self.interrupt(phone, "make")
        _, _, code = self.journeys_on(phone)
        self.assertFalse(any("shutdown" in command for command in phone.commands))
        self.assertEqual(code, 130)

    def test_a_second_ctrl_c_does_not_cut_the_cleaning_up_short(self):
        phone = Phone(WELCOME)
        shut_down = self.interrupt(phone, "shutdown")
        journeys.JOURNEYS = [journey("stopped", stopped_by(signal.SIGINT))]
        _, _, code = self.journeys_on(phone)
        self.assertEqual(shut_down, ["shutdown"])
        self.assertEqual(code, 130)

    def test_ctrl_c_during_the_shutdown_at_the_end_does_not_cut_it_short(self):
        phone = Phone(WELCOME)
        shut_down = self.interrupt(phone, "shutdown")
        journeys.JOURNEYS = [journey("good", passing)]
        _, _, code = self.journeys_on(phone)
        self.assertEqual(shut_down, ["shutdown"])
        self.assertEqual(code, 0)

    def test_ctrl_c_while_a_finished_journey_stops_its_backend_still_stops_it(self):
        self.backend = InterruptedWhileStopping
        journeys.JOURNEYS = [journey("good", passing), journey("next", passing)]
        phone = Phone(WELCOME)
        _, _, code = self.journeys_on(phone)
        self.assertEqual([backend.stopped for backend in self.backends], [True])
        self.assertEqual(phone.actions()[-1], ["xcrun", "simctl", "shutdown", UDID])
        self.assertEqual(code, 130)

    def test_a_second_ctrl_c_does_not_cut_stopping_the_backend_short(self):
        self.backend = InterruptedWhileStopping
        _, _, _, code = self.stop_with(signal.SIGINT, "--keep")
        self.assertEqual([(backend.stopped, backend.tries) for backend in self.backends], [(True, 1)])
        self.assertEqual(code, 130)

    def test_the_command_that_shuts_the_simulator_down_ignores_a_stop_too(self):
        phone = Phone(WELCOME)
        run, seen = phone.run, []

        def looking(command):
            if "shutdown" in command:
                seen.extend(signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM))
            return run(command)

        phone.run = looking
        journeys.JOURNEYS = [journey("good", passing)]
        self.journeys_on(phone)
        # Ignored, and not caught by a handler: only that passes on to the commands started from here.
        self.assertEqual(seen, [signal.SIG_IGN, signal.SIG_IGN])

    def test_a_simulator_that_will_not_shut_down_is_said_in_one_line(self):
        phone = Phone(WELCOME)
        run = phone.run

        def refusing(command):
            if "shutdown" in command:
                raise journeys.Failed("xcrun simctl failed: no such device")
            return run(command)

        phone.run = refusing
        journeys.JOURNEYS = [journey("stopped", stopped_by(signal.SIGINT))]
        _, err, code = self.journeys_on(phone)
        self.assertIn("The simulator could not be shut down: xcrun simctl failed: no such device", err)
        self.assertEqual(code, 130)

    def test_afterwards_the_signals_do_what_they_did_before(self):
        before = [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)]
        self.stop_with(signal.SIGINT)
        self.assertEqual([signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)], before)

    def interrupt(self, phone, word):
        """Sends Ctrl-C while the phone runs the command with this word. Gives back the commands that still ended."""
        run, ended = phone.run, []

        def interrupted(command):
            said = run(command)
            if word in command:
                os.kill(os.getpid(), signal.SIGINT)
                ended.append(word)
            return said

        phone.run = interrupted
        return ended


class ABackendThatIsStillStarting(unittest.TestCase):
    def test_is_stopped_too_when_the_run_is_stopped(self):
        started = []
        popen, sleep = subprocess.Popen, time.sleep

        def silent(command, **options):
            started.append(popen([sys.executable, "-c", "import time; time.sleep(60)"], **options))
            return started[-1]

        def stopped(_):
            time.sleep = sleep  # once: stopping the backend waits too
            raise journeys.Stopped(signal.SIGINT)

        folder = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, folder)
        log = os.path.join(folder, "backend.log")
        self.addCleanup(os.remove, log)
        data = os.path.join(folder, "data")
        os.mkdir(data)
        # journeys.AGENT is the server's folder, which the stand-in is started in: here any folder that exists.
        with mock.patch.object(subprocess, "Popen", silent), mock.patch.object(time, "sleep", stopped), \
                mock.patch.object(tempfile, "mkdtemp", lambda **_: data), mock.patch.object(journeys, "AGENT", folder):
            with self.assertRaises(journeys.Stopped):
                journeys.Backend(log)
        self.addCleanup(started[0].wait)
        self.addCleanup(started[0].kill)
        self.assertIsNotNone(started[0].poll(), "the backend is still running")
        self.assertFalse(os.path.exists(data), "its folder is still there")


class ABackendWithOptions(unittest.TestCase):
    def test_starts_the_stand_in_with_them(self):
        """MAR-10: the journey of the question card needs the made-up family's connection."""
        commands = []

        def recorded(command, **_):
            commands.append(command)
            raise OSError("not started")

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.object(subprocess, "Popen", recorded), \
                mock.patch.object(tempfile, "mkdtemp", lambda **_: folder):
            with self.assertRaises(OSError):
                journeys.Backend(os.path.join(folder, "backend.log"), "--made-up-family")
        self.assertEqual(commands[0][-1], "--made-up-family")

    def test_says_the_mails_its_connection_sent(self):
        backend = journeys.Backend.__new__(journeys.Backend)
        with tempfile.TemporaryDirectory() as backend.folder:
            self.assertEqual(backend.sent(), [])
            with open(os.path.join(backend.folder, journeys.SENT), "w") as sent:
                sent.write("to ann\nto bob\n")
            self.assertEqual(backend.sent(), ["to ann", "to bob"])


class AServerForADevice:
    """Answers as the stand-in does to a device that signs in (docs/contract.md, "Signing in" and "Devices")."""

    def __init__(self):
        import http.server

        asked = self.asked = []
        answers = self.answers = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                asked.append((self.command, self.path, self.headers.get("Authorization"),
                              self.headers.get("Content-Type"), body))
                status, said = answers.get((self.command, self.path), (404, {"detail": "not here"}))
                data = b"" if said is None else json.dumps(said).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_DELETE = answer

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class ADeviceTheRunnerPlays(unittest.TestCase):
    """The journeys of signing in with a code need a second device. The runner is that device: it asks the stand-in
    what an app would ask."""

    def setUp(self):
        self.server = AServerForADevice()
        self.addCleanup(self.server.stop)
        self.backend = journeys.Backend.__new__(journeys.Backend)
        self.backend.port = self.server.port
        self.backend.link = f"http://127.0.0.1:{self.server.port}/pair#the-code"

    def test_a_new_device_asks_for_a_code_with_its_name_and_kind(self):
        self.server.answers[("POST", "/device_authorization")] = (200, {
            "device_code": "secret", "user_code": "WDJB-MJHT", "verification_uri_complete": "x", "interval": 3})
        new = self.backend.new_device("Sam's Mac", "mac")
        self.assertEqual(new.user_code, "WDJB-MJHT")
        self.assertEqual(new.spoken, "W D J B - M J H T", "as the app says a code, letter by letter")
        method, path, _, kind, body = self.server.asked[0]
        self.assertEqual((method, path, kind), ("POST", "/device_authorization", "application/x-www-form-urlencoded"))
        self.assertEqual(body, "client_id=marcel-app&device_name=Sam%27s+Mac&device_kind=mac")

    def test_it_is_not_signed_in_until_the_member_said_yes(self):
        self.server.answers[("POST", "/device_authorization")] = (200, {"device_code": "secret", "user_code": "WDJB-MJHT"})
        new = self.backend.new_device("Sam's Mac", "mac")
        new.interval = 0  # the wait between two questions has a test of its own
        self.server.answers[("POST", "/token")] = (400, {"error": "authorization_pending"})
        self.assertIsNone(new.signed_in())
        self.assertEqual(self.server.asked[-1][4], "client_id=marcel-app&device_code=secret"
                         "&grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Adevice_code")
        self.server.answers[("POST", "/token")] = (200, {"access_token": "its-token", "device": {"id": "dev_2"}})
        device = new.signed_in()
        self.assertEqual((device.token, device.id), ("its-token", "dev_2"))

    def test_it_asks_no_sooner_than_the_server_allows_and_slower_when_told_to(self):
        self.server.answers[("POST", "/device_authorization")] = (200, {
            "device_code": "secret", "user_code": "WDJB-MJHT", "interval": 3})
        new = self.backend.new_device("Sam's Mac", "mac")
        self.assertEqual(new.interval, 3)
        self.server.answers[("POST", "/token")] = (400, {"error": "slow_down"})
        slept = []
        with mock.patch.object(journeys.time, "sleep", slept.append), \
                mock.patch.object(journeys.time, "monotonic", side_effect=[100.0, 100.5, 100.5, 101.0, 101.0]):
            self.assertIsNone(new.signed_in(), "told to slow down is not a no")
            self.assertEqual(slept, [], "the first question waits for nothing")
            self.assertEqual(new.interval, 8)
            new.signed_in()
        self.assertEqual(slept, [7.5], "the next one waits out what is left of eight seconds")

    def test_a_no_or_a_code_that_ran_out_stops_the_journey_with_the_servers_word(self):
        self.server.answers[("POST", "/device_authorization")] = (200, {"device_code": "secret", "user_code": "WDJB-MJHT"})
        new = self.backend.new_device("Sam's Mac", "mac")
        self.server.answers[("POST", "/token")] = (400, {"error": "access_denied"})
        with self.assertRaisesRegex(journeys.Failed, "access_denied"):
            new.signed_in()

    def test_the_first_device_signs_in_with_the_pairing_link(self):
        self.server.answers[("POST", "/pair")] = (200, {"token": "first-token", "device": {"id": "dev_1"}})
        device = self.backend.first_device("Sam's Mac", "mac")
        self.assertEqual((device.token, device.id), ("first-token", "dev_1"))
        self.assertEqual(json.loads(self.server.asked[0][4]),
                         {"code": "the-code", "device": {"name": "Sam's Mac", "kind": "mac"}})

    def test_a_signed_in_device_lists_the_devices_and_knows_when_it_is_signed_out(self):
        device = journeys.Device(self.backend, "its-token", "dev_2")
        self.server.answers[("GET", "/devices")] = (200, {"devices": [{"id": "dev_1", "name": "iPhone", "kind": "iphone"},
                                                                    {"id": "dev_2", "name": "Sam's Mac", "kind": "mac"}]})
        self.assertEqual(device.names(), ["iPhone", "Sam's Mac"])
        self.assertEqual(self.server.asked[-1][2], "Bearer its-token")
        self.server.answers[("GET", "/devices")] = (401, {"detail": "unknown or missing app token"})
        self.assertIsNone(device.names(), "signed out: the server no longer knows its token")

    def test_a_signed_in_device_reads_who_asks_and_says_yes(self):
        device = journeys.Device(self.backend, "its-token", "dev_1")
        self.server.answers[("GET", "/sign-in-requests/WDJB-MJHT")] = (200, {"device": {"name": "iPhone", "kind": "iphone"}})
        self.assertEqual(device.who_asks("WDJB-MJHT"), ("iPhone", "iphone"))
        self.server.answers[("POST", "/sign-in-requests/WDJB-MJHT")] = (204, None)
        device.lets_in("WDJB-MJHT")
        self.assertEqual(self.server.asked[-1][:3], ("POST", "/sign-in-requests/WDJB-MJHT", "Bearer its-token"))
        self.assertEqual(json.loads(self.server.asked[-1][4]), {"approve": True})

    def test_a_backend_that_does_not_listen_yet_is_asked_again_and_one_that_never_does_stops_the_journey(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            free = taken.getsockname()[1]
        self.backend.port = free
        later = AServerForADevice.__new__(AServerForADevice)

        def start():
            time.sleep(0.6)
            import http.server

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header("Content-Length", "15")
                    self.end_headers()
                    self.wfile.write(b'{"devices": []}')

                def log_message(self, *_):
                    pass

            later.server = http.server.ThreadingHTTPServer(("127.0.0.1", free), Handler)
            later.server.serve_forever()

        threading.Thread(target=start, daemon=True).start()
        self.assertEqual(journeys.Device(self.backend, "its-token", "dev_1").names(), [])
        later.stop()
        with mock.patch.object(journeys, "BACKEND_LISTENS", 0.5):
            with self.assertRaisesRegex(journeys.Failed, "did not answer GET /devices"):
                journeys.Device(self.backend, "its-token", "dev_1").names()

    def test_what_the_server_refuses_stops_the_journey_and_says_what_was_asked(self):
        device = journeys.Device(self.backend, "its-token", "dev_1")
        with self.assertRaisesRegex(journeys.Failed, r"GET /sign-in-requests/NOPE-NOPE.*404"):
            device.who_asks("NOPE-NOPE")


class AMacTheStandInPlays(unittest.TestCase):
    """The journeys of a project need a Mac that lends a folder and can be off. The server's stand-in device is that
    Mac; the runner lets it in, starts it and stops it."""

    SAID = ("The Mac is let in. Its id: dev_a1b2c3d4\nIts app token: the-macs-token\n"
            "Start it with a folder to lend; while it runs the Mac is on:\n  uv run python -m tests.support.stand_in_device …\n")

    def test_its_id_and_token_are_read_from_what_the_backend_printed(self):
        self.assertEqual(journeys.StandInMac.let_in(self.SAID), ("dev_a1b2c3d4", "the-macs-token"))
        with self.assertRaisesRegex(journeys.Failed, "did not say which Mac"):
            journeys.StandInMac.let_in("Pair the app first: a new device is let in by one that is signed in.")

    def mac(self, backend=None, token="the-macs-token", log=os.devnull):
        mac = journeys.StandInMac(backend or mock.Mock(port=50123), "MacBook", "dev_a1b2c3d4", token,
                                  "Garden plans", {"quote.txt": "Stones: 1,240 euros\n"}, log)
        self.addCleanup(mac.stop)
        return mac

    def test_it_lends_a_folder_of_that_name_with_the_files_in_it(self):
        mac = self.mac()
        self.assertEqual(os.path.basename(mac.lent), "Garden plans")
        with open(os.path.join(mac.lent, "quote.txt")) as file:
            self.assertEqual(file.read(), "Stones: 1,240 euros\n")
        self.assertEqual(mac.folder_id, "fld_garden_plans", "as the stand-in device names a folder")

    def test_it_is_on_when_the_backend_says_its_link_is_open(self):
        backend = mock.Mock(port=50123)
        mac = self.mac(backend)
        backend.asked.return_value = {"devices": [{"id": "dev_other", "on": True}, {"id": "dev_a1b2c3d4", "on": False}]}
        self.assertFalse(mac.is_on())
        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": True}]}
        self.assertTrue(mac.is_on())
        backend.asked.assert_called_with("GET", "/devices", 200, token="the-macs-token")

    def test_started_it_runs_the_stand_in_device_with_its_token_and_folder_and_stopped_it_is_gone(self):
        backend = mock.Mock(port=50123)
        mac = self.mac(backend)
        started = []
        popen = subprocess.Popen

        def recorded(command, **options):
            started.append(command)
            return popen([sys.executable, "-c", "import time; time.sleep(60)"], **options)

        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": True}]}
        with mock.patch.object(subprocess, "Popen", recorded), mock.patch.object(journeys, "AGENT", os.getcwd()):
            mac.on()
            mac.on()
        self.assertEqual(len(started), 1, "a Mac that is on is not started again")
        self.assertEqual(started[0][2:], ["python", "-m", "tests.support.stand_in_device", "--server",
                                          "http://127.0.0.1:50123", "--token=the-macs-token", "--kind", "mac",
                                          "--folder", mac.lent])
        process = mac.process
        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": False}]}
        mac.off()
        self.assertIsNotNone(process.poll(), "its process still runs")
        self.assertIsNone(mac.process)
        top = mac.top
        mac.stop()
        self.assertFalse(os.path.exists(top), "its folder is still there")

    def test_a_token_that_starts_with_a_dash_is_still_read_as_the_token(self):
        """A token is random letters, digits, `-` and `_`, so about one in sixty-four starts with a dash. Given as a
        word of its own after `--token`, the stand-in device takes it for an option and stops: "expected one
        argument". The Mac then never comes on (journey 28, twice)."""
        backend = mock.Mock(port=50123)
        mac = self.mac(backend, token="-Zq_x7")
        started = []
        popen = subprocess.Popen

        def recorded(command, **options):
            started.append(command)
            return popen([sys.executable, "-c", "import time; time.sleep(60)"], **options)

        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": True}]}
        with mock.patch.object(subprocess, "Popen", recorded), mock.patch.object(journeys, "AGENT", os.getcwd()):
            mac.on()
        # As the stand-in device reads its arguments (src/server/tests/support/stand_in_device.py).
        reads = argparse.ArgumentParser(exit_on_error=False)
        reads.add_argument("--server", required=True)
        reads.add_argument("--token", required=True)
        reads.add_argument("--kind", choices=("mac", "iphone"), default="mac")
        reads.add_argument("--folder")
        read = reads.parse_args(started[0][5:])
        self.assertEqual(read.token, "-Zq_x7")
        self.assertEqual(read.folder, mac.lent)

    def test_a_mac_whose_program_stops_as_it_starts_says_what_it_said_and_does_not_wait(self):
        backend = mock.Mock(port=50123)
        log = os.path.join(tempfile.mkdtemp(), "mac.log")
        mac = self.mac(backend, log=log)
        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": False}]}
        popen = subprocess.Popen
        stops = [sys.executable, "-c", "import sys; print('error: argument --token: expected one argument'); sys.exit(2)"]
        began = time.monotonic()
        with mock.patch.object(subprocess, "Popen", lambda command, **options: popen(stops, **options)), \
                mock.patch.object(journeys, "AGENT", os.getcwd()), mock.patch.object(journeys, "MAC_ON", 30.0):
            with self.assertRaisesRegex(journeys.Failed, "(?s)MacBook stopped as it started.*expected one argument") as failed:
                mac.on()
        self.assertLess(time.monotonic() - began, 10.0, "it waited as if the Mac could still come on")
        self.assertNotIn("is not on after", str(failed.exception))

    def test_a_mac_that_does_not_come_on_stops_the_journey(self):
        backend = mock.Mock(port=50123)
        mac = self.mac(backend)
        backend.asked.return_value = {"devices": [{"id": "dev_a1b2c3d4", "on": False}]}
        popen = subprocess.Popen
        with mock.patch.object(subprocess, "Popen", lambda command, **options: popen(
                [sys.executable, "-c", "import time; time.sleep(60)"], **options)), \
                mock.patch.object(journeys, "AGENT", os.getcwd()), mock.patch.object(journeys, "MAC_ON", 1.0):
            with self.assertRaisesRegex(journeys.Failed, "MacBook is not on"):
                mac.on()

    def test_a_backend_that_stops_stops_its_macs(self):
        backend = journeys.Backend.__new__(journeys.Backend)
        backend.folder = tempfile.mkdtemp()
        backend.process = mock.Mock()
        backend.process.poll.return_value = 0
        mac = mock.Mock()
        backend.macs = [mac]
        backend.stop()
        mac.stop.assert_called_once()


class TheCodeOnScreen(unittest.TestCase):
    def test_is_read_from_how_the_app_says_it_letter_by_letter(self):
        self.assertEqual(journeys.code_on(["Let this device in", "The code to scan", "W D J B - M J H T",
                                           "Waiting for your yes…"]), "WDJB-MJHT")

    def test_is_not_there_while_the_app_still_asks_for_it(self):
        self.assertIsNone(journeys.code_on(["Sign in with another device", "Show the code"]))
        self.assertIsNone(journeys.code_on(["W D J B", "A B C D - E F G"]))


class PairedWithOptions(Steps):
    def test_hands_them_to_the_new_backend(self):
        _, tester = self.phone_and_tester(WELCOME)
        tester.start_backend("--made-up-family")
        self.assertEqual(self.backend_options, [("--made-up-family",)])


class WhatThePhoneSaid(Steps):
    def expect(self, clock, *said):
        """Looks at what the phone says at these moments, expecting that it could not tell where it is."""
        _, tester = self.phone_and_tester(WELCOME)
        tester.backend = mock.Mock()
        tester.backend.phone_said.side_effect = said
        with mock.patch.object(journeys.time, "monotonic", side_effect=clock):
            tester.phone_answers(journeys.NO_POSITION)

    def test_in_time_and_as_expected_passes(self):
        self.expect([100.0, 100.0 + journeys.IN_TIME], None, f'{{"error":"{journeys.NO_POSITION}"}}')

    def test_nothing_in_time_by_the_clock_fails(self):
        with self.assertRaises(journeys.Failed) as failed:
            self.expect([100.0, 100.1 + journeys.IN_TIME], None)
        self.assertIn("had not answered Marcel after 15 s", str(failed.exception))

    def test_something_else_fails_with_what_it_said(self):
        with self.assertRaises(journeys.Failed) as failed:
            self.expect([100.0], '{"error":"Something else"}')
        self.assertIn("Something else", str(failed.exception))

    def answers(self, said, *checks):
        """Checks the phone's answers in turn against what the backend gives at each look."""
        _, tester = self.phone_and_tester(WELCOME)
        tester.backend = mock.Mock()
        tester.backend.phone_said.side_effect = said
        with mock.patch.object(journeys.time, "monotonic", return_value=100.0):
            for parts, without in checks:
                tester.phone_answers(*parts, without=without)

    def test_answers_are_taken_one_at_a_time_whether_they_are_read_together_or_not(self):
        """MAR-231: the contacts' answer, then the hand-off's."""
        for said in (['{"people":["Anna"]}\n{"opened":"message"}\n'],
                     ['{"people":["Anna"]}\n', None, '{"opened":"message"}\n']):
            self.answers(said, (('"Anna"',), ()), (('"opened":"message"',), ()))

    def test_an_answer_with_what_must_not_be_said_fails_with_it(self):
        with self.assertRaises(journeys.Failed) as failed:
            self.answers(['{"people":["Anna","Hanna"]}\n'], (('"Anna"',), ("Hanna", "Bob")))
        self.assertIn('with Hanna.', str(failed.exception))

    def test_the_next_answer_is_checked_not_a_later_one(self):
        with self.assertRaises(journeys.Failed) as failed:
            self.answers(['{"people":["Anna"]}\n{"opened":"message"}\n'], (('"opened"',), ()))
        self.assertIn('{"people":["Anna"]}, without "opened"', str(failed.exception))

    def test_the_phones_the_backend_lets_in_are_counted_from_its_family_file(self):
        backend = journeys.Backend.__new__(journeys.Backend)
        with tempfile.TemporaryDirectory() as backend.folder:
            with open(os.path.join(backend.folder, "family.json"), "w") as family:
                family.write('[{"id": "tess", "phones": [{"id": "1"}, {"id": "2"}]}, {"id": "cas", "phones": []}]')
            self.assertEqual(backend.phones_paired(), 2)

    def test_is_read_once_from_the_backends_folder(self):
        backend = journeys.Backend.__new__(journeys.Backend)
        with tempfile.TemporaryDirectory() as backend.folder:
            self.assertIsNone(backend.phone_said())
            for written, read in (("", None), ("Gent", "Gent")):
                with open(os.path.join(backend.folder, "phone-said"), "w") as said:
                    said.write(written)
                self.assertEqual(backend.phone_said(), read)
            self.assertIsNone(backend.phone_said())


class ThePhonesContacts(Steps):
    def test_are_added_to_the_simulator_from_a_vcard(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.add_contacts(journeys.PEOPLE)
        [added] = [command for command in phone.commands if "addmedia" in command]
        self.assertEqual(added[:4], ["xcrun", "simctl", "addmedia", UDID])
        self.assertTrue(added[4].endswith(".vcf"))
        self.assertFalse(os.path.exists(added[4]), "the vCard is left behind")

    def test_the_member_allows_or_refuses_them_beforehand(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.contacts_are(allowed=False)
        tester.contacts_are(allowed=True)
        privacy = [command[3:] for command in phone.commands if command[2:3] == ["privacy"]]
        self.assertEqual(privacy, [[UDID, "revoke", "contacts", hands.BUNDLE_ID],
                                   [UDID, "grant", "contacts", hands.BUNDLE_ID]])

    def test_what_was_handed_off_is_seen_in_messages_not_in_marcel(self):
        messages = [node("Application", "Messages", children=[text("I am late")])]
        phone, tester = self.phone_and_tester(screen(text("You said: Text Anna I am late")), messages)
        tester.see_in("Messages", "I am late")

    def test_in_marcel_it_is_not_handed_off(self):
        phone, tester = self.phone_and_tester(screen(text("You said: Text Anna I am late")))
        with self.assertRaises(journeys.Failed) as failed:
            tester.see_in("Messages", "I am late", timeout=1)
        self.assertIn('"I am late" is not in Messages', str(failed.exception))

    def test_coming_back_opens_the_app_as_it_was(self):
        phone, tester = self.phone_and_tester(WELCOME)
        tester.come_back()
        [launched] = [command for command in phone.commands if "launch" in command]
        self.assertEqual(launched[2:], ["launch", UDID, hands.BUNDLE_ID])


class HoldingAnswersBack(unittest.TestCase):
    def test_writes_how_many_pieces_may_come_in_the_backends_folder_until_they_may_go_on(self):
        backend = journeys.Backend.__new__(journeys.Backend)
        with tempfile.TemporaryDirectory() as backend.folder:
            backend.hold_answers(after=1)
            with open(os.path.join(backend.folder, "held")) as held:
                self.assertEqual(held.read(), "1")
            backend.let_answers_go()
            self.assertEqual(os.listdir(backend.folder), [])


PROCESSES = f"""  405     1 /usr/libexec/locationd
 8000     1 launchd_sim /Devices/ANOTHER-UDID/data/var/run/launchd_bootstrap.plist
 8001  8000 /Runtimes/iOS 26.4.simruntime/RuntimeRoot/usr/libexec/locationd
 9000     1 launchd_sim /Devices/{UDID}/data/var/run/launchd_bootstrap.plist
 9001  9000 /Runtimes/iOS 26.4.simruntime/RuntimeRoot/usr/libexec/locationd
 9002  9000 /Runtimes/iOS 26.4.simruntime/RuntimeRoot/GeoServices.framework/geod
"""


class AnIosServiceThatIsStuck(Steps):
    def stuck(self, service, then=lambda: None, processes=PROCESSES):
        phone, _ = self.phone_and_tester(WELCOME)
        answers = phone.run
        phone.run = lambda command: (answers(command), processes if command[0] == "ps" else "")[1]
        tester = journeys.Tester(hands.Phone(phone.run, phone.sleep), FakeBackend)
        try:
            with tester.stuck(service):
                phone.commands.append(["meanwhile"])
                then()
        finally:
            self.did = [command for command in phone.commands if command[0] in ("kill", "meanwhile")]

    def test_is_the_one_of_this_simulator_and_goes_on_afterwards(self):
        self.stuck("locationd")
        self.assertEqual(self.did, [["kill", "-STOP", "9001"], ["meanwhile"], ["kill", "-CONT", "9001"]])

    def test_goes_on_also_when_a_step_fails(self):
        def fails():
            raise journeys.Failed("not on screen")

        with self.assertRaises(journeys.Failed):
            self.stuck("geod", fails)
        self.assertEqual(self.did, [["kill", "-STOP", "9002"], ["meanwhile"], ["kill", "-CONT", "9002"]])

    def test_that_does_not_run_fails_the_step(self):
        with self.assertRaises(journeys.Failed) as failed:
            self.stuck("geod", processes=PROCESSES.replace("/geod", "/other"))
        self.assertIn("geod", str(failed.exception))
        self.assertEqual(self.did, [])


class EnglishOnScreen(unittest.TestCase):
    """The Dutch journey's look for English: a text of the app's catalogs, in English, on screen (MAR-250)."""

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        os.makedirs(os.path.join(folder, "Kit"))
        os.makedirs(os.path.join(folder, ".build", "copy"))
        entries = {
            "Try again": {"localizations": {"nl": {"stringUnit": {"value": "Opnieuw proberen"}}}},
            "Message to %@": {"localizations": {"nl": {"stringUnit": {"value": "Bericht aan %@"}}}},
            "Step %1$lld of %2$lld": {"localizations": {"nl": {"stringUnit": {"value": "Stap %1$lld van %2$lld"}}}},
            "Marcel": {"localizations": {"nl": {"stringUnit": {"value": "Marcel"}}}},
            "‹": {"shouldTranslate": False},
        }
        for where in ("Kit", os.path.join(".build", "copy")):
            with open(os.path.join(folder, where, "Localizable.xcstrings"), "w") as file:
                json.dump({"strings": entries}, file)
        self.english = journeys.english_texts(folder)

    def element(self, label, kind="Button", value=""):
        return hands.Element(kind, label, value, 0, 0, 0.0, 0.0)

    def test_only_texts_whose_dutch_differs_and_not_twice_from_a_build_copy(self):
        self.assertEqual(len(self.english), 3)

    def test_an_english_label_or_a_part_of_one_is_found(self):
        found = journeys.english_on([
            self.element("Try again"), self.element("Juno, Message to Juno"), self.element("Step 2 of 3"),
            self.element("Opnieuw proberen"), self.element("Marcel"),
        ], self.english)
        self.assertEqual(found, ["Try again", "Juno, Message to Juno", "Step 2 of 3"])

    def test_values_count_too_but_the_keyboard_and_the_stand_in_reply_do_not(self):
        found = journeys.english_on([
            self.element("Field", kind="TextField", value="Try again"), self.element("Try again", kind="Key"),
            self.element("You said: Try again"), self.element("Heard 1. Last: Try again"),
        ], self.english)
        self.assertEqual(found, ["Try again"])


class TheThirtyOne(unittest.TestCase):
    def test_are_thirty_one_with_different_names_and_each_says_what_it_checks(self):
        self.assertEqual(len(journeys.JOURNEYS), 31)
        self.assertEqual(len({journey.name for journey in journeys.JOURNEYS}), 31)
        for journey in journeys.JOURNEYS:
            self.assertTrue(journey.starts and journey.does and journey.must_see, journey.name)

    def test_the_first_is_the_one_from_a_fresh_install_to_a_first_answer(self):
        self.assertEqual(journeys.JOURNEYS[0].name, "first-answer")

    def test_the_list_says_where_each_starts_what_it_does_and_what_must_be_on_screen(self):
        listed = journeys.listing()
        for journey in journeys.JOURNEYS:
            self.assertIn(journey.name, listed)
            self.assertIn(journey.must_see, listed)


class TheGuide(unittest.TestCase):
    """docs/testing-the-app.md lists the journeys for a reader. A journey can be started by its number, so a guide
    that numbers them differently sends somebody to the wrong one."""

    def setUp(self):
        with open(journeys.GUIDE) as guide:
            self.guide = guide.read()

    def rows(self) -> list[list[str]]:
        """The cells of each row of the guide's table of journeys."""
        table = self.guide[self.guide.index(journeys.TABLE_HEAD) + len(journeys.TABLE_HEAD):].split("\n\n")[0]
        return [[cell.strip() for cell in row.strip().strip("|").split(" | ")] for row in table.splitlines()]

    def test_its_table_has_every_journey_under_the_runners_number_and_name(self):
        listed = [(row[0], row[1]) for row in self.rows()]
        self.assertEqual(listed, [(str(number), one.name) for number, one in enumerate(journeys.JOURNEYS, start=1)])
        self.assertEqual(len(listed), 31)

    def test_its_table_is_the_runners_own_word_for_word(self):
        self.assertIn(journeys.table() + "\n", self.guide, "Paste `journeys.py --table` into docs/testing-the-app.md")

    def test_it_says_how_many_there_are(self):
        self.assertIn("## The thirty-one fixed journeys", self.guide)
        self.assertEqual(len(journeys.JOURNEYS), 31)

    def test_the_journeys_it_names_in_its_text_are_the_runners(self):
        names = {one.name for one in journeys.JOURNEYS}
        sample = re.findall(r"^(?:PASS|FAIL) +(\d+) (\S+)", self.guide, re.M)
        self.assertTrue(sample)
        for number, name in sample:
            self.assertEqual(journeys.JOURNEYS[int(number) - 1].name, name)
        for picture_number, name in re.findall(r"journeys/(\d\d)-([a-z-]+)\.png", self.guide):
            self.assertIn(name, names)
            self.assertEqual(journeys.JOURNEYS[int(picture_number) - 1].name, name)


if __name__ == "__main__":
    unittest.main()
