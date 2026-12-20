from unittest import TestCase
from unittest.mock import patch
import smtplib
import ssl

from app.services import email_service as mail


@patch.multiple(mail, SMTP_HOST="smtp.example.org", SMTP_USER="test", SMTP_PASSWORD="fixture")
class MailTests(TestCase):
    def test_no_downgrade_on_custom_port(self):
        with patch.object(mail, "SMTP_PORT", 2525), patch.object(smtplib, "SMTP") as connect:
            server = connect.return_value.__enter__.return_value
            server.starttls.side_effect = smtplib.SMTPNotSupportedError()
            with self.assertRaises(smtplib.SMTPNotSupportedError):
                mail.send_email("a@example.org", "subject", "body")
            self.assertTrue(server.starttls.call_args.kwargs["context"].check_hostname)
            server.login.assert_not_called()
            server.send_message.assert_not_called()

    def test_implicit_tls(self):
        with patch.object(mail, "SMTP_PORT", 465), patch.object(smtplib, "SMTP_SSL") as connect:
            self.assertTrue(mail.send_email("a@example.org", "subject", "body"))
            self.assertEqual(connect.call_args.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
            server = connect.return_value.__enter__.return_value
            server.starttls.assert_not_called()
            server.send_message.assert_called_once()
