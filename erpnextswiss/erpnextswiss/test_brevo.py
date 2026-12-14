import unittest
from unittest.mock import Mock, patch

import requests

from erpnextswiss.erpnextswiss.brevo import BrevoAPI, BrevoError


def response(status=200, data=None):
    result = Mock(status_code=status, headers={}, content=b"{}")
    result.json.return_value = data if data is not None else {}
    return result


class TestBrevoAPI(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.api = BrevoAPI(api_key="test-key", session=self.session)

    def test_upsert_never_resets_blacklists_or_force_merges(self):
        self.session.request.return_value = response(201, {"id": 1})
        self.api.upsert_contact("test@example.com", {"FIRSTNAME": "Test"}, [87])
        payload = self.session.request.call_args.kwargs["json"]
        self.assertEqual(payload, {"email": "test@example.com", "attributes": {"FIRSTNAME": "Test"},
                                   "listIds": [87], "updateEnabled": True})

    def test_empty_update_response_and_encoded_identifier(self):
        self.session.request.return_value = response(204)
        self.assertEqual(self.api.update_contact("a+b@example.com", {"MIETRECHT": []}), {})
        self.assertTrue(self.session.request.call_args.args[1].endswith("a%2Bb%40example.com"))

    def test_missing_contact_only_accepts_404(self):
        self.session.request.return_value = response(404)
        self.assertIsNone(self.api.get_contact("missing@example.com"))
        self.session.request.return_value = response(401)
        with self.assertRaises(BrevoError):
            self.api.get_contact("missing@example.com")

    @patch("erpnextswiss.erpnextswiss.brevo.time.sleep")
    def test_rate_limit_retry_and_timeout(self, sleep):
        limited = response(429)
        limited.headers = {"Retry-After": "2"}
        self.session.request.side_effect = [limited, response(200, {"id": 1})]
        self.assertEqual(self.api.get_contact(1), {"id": 1})
        sleep.assert_called_once_with(2.0)
        self.assertEqual(self.session.request.call_args.kwargs["timeout"], 20)

    def test_paginated_list(self):
        self.session.request.side_effect = [response(data={"contacts": [{"id": 1}], "count": 2}),
                                            response(data={"contacts": [{"id": 2}], "count": 2})]
        self.assertEqual(list(self.api.get_list_contacts(87)), [{"id": 1}, {"id": 2}])
        self.assertEqual(self.session.request.call_args.kwargs["params"]["offset"], 1)

    def test_list_partial_failure_is_not_success(self):
        self.session.request.return_value = response(201, {"failure": ["test@example.com"]})
        with self.assertRaises(BrevoError):
            self.api.add_contacts_to_list(87, ["test@example.com"])

    def test_mail_timeout_is_uncertain_and_not_retried(self):
        self.session.request.side_effect = requests.Timeout("a response may have been lost")
        with self.assertRaises(BrevoError) as raised:
            self.api.send_transactional_email([{"email": "test@example.com"}], 12)
        self.assertTrue(raised.exception.ambiguous)
        self.assertEqual(self.session.request.call_count, 1)

    def test_mail_server_error_is_uncertain_but_4xx_is_rejected(self):
        for status, ambiguous in ((500, True), (429, False), (400, False)):
            self.session.request.reset_mock()
            self.session.request.return_value = response(status)
            with self.assertRaises(BrevoError) as raised:
                self.api.send_transactional_email([{"email": "test@example.com"}], 12)
            self.assertEqual(raised.exception.ambiguous, ambiguous)
            self.assertEqual(self.session.request.call_count, 1)

    def test_mail_requires_acceptance_id(self):
        self.session.request.return_value = response(201)
        with self.assertRaises(BrevoError) as raised:
            self.api.send_transactional_email([{"email": "test@example.com"}], 12)
        self.assertTrue(raised.exception.ambiguous)

    def test_duplicate_idempotency_key_requires_inspection_instead_of_retry(self):
        self.session.request.return_value = response(400, {"code": "duplicate_parameter"})
        with self.assertRaises(BrevoError) as raised:
            self.api.send_transactional_email([{"email": "test@example.com"}], 12)
        self.assertTrue(raised.exception.ambiguous)

    def test_mail_uses_template_params_and_idempotency_header(self):
        self.session.request.return_value = response(201, {"messageId": "accepted"})
        self.api.send_transactional_email([{"email": "test@example.com"}], 12,
                                           params={"order_number": "A-1"},
                                           idempotency_key="497f6eca-6276-4993-bfeb-53cbbbba6f08")
        payload = self.session.request.call_args.kwargs["json"]
        self.assertEqual(payload["templateId"], 12)
        self.assertEqual(payload["params"], {"order_number": "A-1"})
        self.assertEqual(payload["headers"], {"IdempotencyKey": "497f6eca-6276-4993-bfeb-53cbbbba6f08"})


if __name__ == "__main__":
    unittest.main()
