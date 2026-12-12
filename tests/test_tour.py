import json
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from voyage.tour import MAX_COPY, TOURS, _server_boot

APP = str(Path(__file__).resolve().parents[1] / "app.py")


class TourTests(unittest.TestCase):
    def test_tours_cover_each_page_in_reading_order(self):
        self.assertEqual(set(TOURS), {"Overview", "Voyages", "AI Assistant", "Analytics"})
        self.assertEqual([s[1] for s in TOURS["Analytics"]], [
            "Choose a vessel", "Choose a cargo", "Set the lift", "Price the bunkers", "Compare what you can use",
            "Rank one cargo", "Fleet KPIs", "Every pairing at once", "TCE against laycan slack",
            "Where the freight revenue goes", "Voyage time by stage", "Bunker-month sensitivity",
            "Lift sensitivity", "Revenue to contribution", "Share the analysis"])
        self.assertEqual([s[1] for s in TOURS["Overview"][-3:]], ["Fleet timeline", "Next availability", "Ask Shippy"])
        for page, steps in TOURS.items():
            self.assertEqual(len(set(step[0] for step in steps)), len(steps), page)
            for selector, title, body in steps:
                self.assertLessEqual(len(body), MAX_COPY, (page, title))
                self.assertTrue(selector and title and body)
                self.assertFalse(body.endswith("!"))

    def test_replay_closes_profile_and_resets_every_page_tour(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        script = next(h.proto.body for h in app.get("html") if "kfTour.start" in h.proto.body)
        self.assertIn('window.kfTour.start("Overview", ', script)
        self.assertTrue(script.rstrip().endswith(f'{json.dumps(_server_boot())});</script>'))
        self.assertNotIn("innerHTML", script)  # markup inside the script would be stripped by the sanitiser
        next(r for r in app.radio if r.label == "Navigation").set_value("Voyages").run()
        script = next(h.proto.body for h in app.get("html") if "kfTour.start" in h.proto.body)
        self.assertIn('window.kfTour.start("Voyages", ', script)
        self.assertIn(json.dumps(TOURS["Voyages"][0][0]), script)
        for page in ("Voyages", "Dataset"):
            app.radio(key="page").set_value(page).run()
            app.session_state.profile_menu = True
            app.button(key="replay_tour").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.session_state.profile_menu)
            script = next(h.proto.body for h in app.get("html") if "kfTour.replay(" in h.proto.body)
            self.assertIn(f'window.kfTour.replay({json.dumps(page)}, ', script)
            self.assertTrue(script.rstrip().endswith(f'{json.dumps(list(TOURS))});</script>'))

    def test_seen_state_is_tied_to_this_server_run(self):
        boot = _server_boot()
        self.assertEqual(boot, _server_boot())  # stable across reruns and refreshes
        app = AppTest.from_file(APP, default_timeout=30).run()
        script = next(h.proto.body for h in app.get("html") if "kfTour.start" in h.proto.body)
        self.assertIn(json.dumps(boot) + ");", script)
        _server_boot.clear()  # what a restart does
        self.assertNotEqual(boot, _server_boot())

    def test_form_submit_buttons_follow_the_theme(self):
        css = (Path(__file__).resolve().parents[1] / "voyage" / "dashboard.css").read_text(encoding="utf-8")
        self.assertIn('[data-testid="stFormSubmitButton"] button{', css.replace(",", "{", 0))
        self.assertIn('button[kind="primaryFormSubmit"]', css)


if __name__ == "__main__":
    unittest.main()
