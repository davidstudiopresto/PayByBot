import unittest
import unittest.mock
from unittest.mock import patch

from pydantic import ValidationError

from paybybot3 import web
from paybybot3.bot import Bot

# What the official web app sends with a card payment (clientBrowserDetails): the bank's 3-D Secure uses it to let a
# payment through without asking the card holder.
DEVICE = {"browserAcceptHeader": "text/html", "browserColorDepth": 24, "browserJavaEnabled": False,
          "browserLanguage": "fr-FR", "browserScreenHeight": 844, "browserScreenWidth": 390,
          "browserTimeZone": 60, "browserUserAgent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}


def job_request(bot, amount):
    sent = {}

    def graphql(query, variables):
        sent.update(variables)
        return {"createJobV1": {"createJobResponse": {"jobId": "j"}}}

    with patch.object(Bot, "_graphql", side_effect=graphql):
        bot._create_job("s", "v", "t", False, "{}", amount=amount, paymentAccountId="card")
    return sent["input"]["request"]


class CardPayment(unittest.TestCase):
    def test_the_card_holders_device_goes_with_the_card(self):
        bot = Bot.__new__(Bot)
        bot.browser_details = DEVICE
        details = job_request(bot, {"amount": 9.5, "currency": "EUR"})["paymentMethod"]["paymentDetails"]
        self.assertEqual(details["clientBrowserDetails"], DEVICE)
        self.assertEqual(details["paymentAccountId"], "card")

    def test_no_device_known_sends_none(self):
        details = job_request(Bot.__new__(Bot), {"amount": 9.5, "currency": "EUR"})["paymentMethod"]["paymentDetails"]
        self.assertNotIn("clientBrowserDetails", details)


class SameBrowser(unittest.TestCase):
    def sent_headers(self, bot):
        answer = unittest.mock.MagicMock(status_code=200)
        answer.json.return_value = {"data": {}}
        with patch("paybybot3.bot.requests.post", return_value=answer) as post:
            bot._graphql("query { x }")
        return post.call_args.kwargs["headers"]

    def test_requests_come_from_the_card_holders_browser(self):
        bot = Bot.__new__(Bot)
        bot.authorization = "Bearer t"
        bot.browser_details = DEVICE
        headers = self.sent_headers(bot)
        self.assertEqual(headers["User-Agent"], DEVICE["browserUserAgent"])
        self.assertEqual(headers["Accept-Language"], "fr-FR")

    def test_no_device_known_keeps_the_usual_browser(self):
        bot = Bot.__new__(Bot)
        bot.authorization = "Bearer t"
        self.assertEqual(self.sent_headers(bot)["User-Agent"], Bot.base_headers["User-Agent"])


class SavedDevice(unittest.TestCase):
    def setUp(self):
        self.s = web.UserSession("demo", "", demo=True)
        self.s.demo = False  # behave like a real local account
        self.current = patch.object(web, "current", return_value=self.s)
        self.current.start()

    def tearDown(self):
        self.current.stop()

    def test_the_device_seen_on_paybybot_is_sent_when_paying(self):
        web.save_device(web.Device(**DEVICE), "t")
        seen = {}

        def call(name, *a, **k):
            seen["device"] = getattr(self.s.bot, "browser_details", None)
            raise RuntimeError("stop here")

        with patch.object(self.s, "call", side_effect=call), self.assertRaises(RuntimeError):
            web.pay_and_confirm(self.s, "75005", "101", "7", "Days", "AB123CD", "card")
        self.assertEqual(seen["device"], DEVICE)

    def test_adding_a_week_also_sends_the_device(self):
        web.save_device(web.Device(**DEVICE), "t")
        seen = {}

        def call(name, *a, **k):
            seen["device"] = getattr(self.s.bot, "browser_details", None)
            raise RuntimeError("stop here")

        from datetime import datetime, timezone
        ticket = {"expireTime": datetime.now(timezone.utc), "parkingSessionId": "p"}
        row = {"location": "75005", "plate": "AB123CD", "duration": 7, "unit": "Days", "rate": "101"}
        with patch.object(self.s, "call", side_effect=call), self.assertRaises(RuntimeError):
            web.extend_and_confirm(self.s, ticket, row, "card")
        self.assertEqual(seen["device"], DEVICE)

    def test_an_unreadable_device_never_stops_the_payment(self):
        with patch.object(web, "device_of", side_effect=RuntimeError("store down")), \
                patch.object(self.s, "call", side_effect=RuntimeError("paid")) as call, \
                self.assertRaises(RuntimeError):
            web.pay_and_confirm(self.s, "75005", "101", "7", "Days", "AB123CD", "card")
        self.assertEqual(call.call_args[0][0], "pay")

    def test_junk_is_refused(self):
        with self.assertRaises(ValidationError):
            web.Device(**{**DEVICE, "browserUserAgent": "x" * 2000})
        with self.assertRaises(ValidationError):
            web.Device(**{**DEVICE, "browserScreenWidth": -1})


if __name__ == "__main__":
    unittest.main()
