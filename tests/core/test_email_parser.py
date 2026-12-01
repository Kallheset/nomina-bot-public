from datetime import date
from decimal import Decimal
from email.message import EmailMessage
from unittest.mock import patch

import pytest


def test_extracts_tier_counts_for_the_reported_week_start():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
    )

    assert extractor.parse_distance_tiers(
        "Weekly summary\nWeek starting: 2026-03-02\nT1: 5, T2: 2, T3: 1"
    ) == {date(2026, 3, 2): (5, 2, 1)}


def test_ignores_summaries_outside_the_requested_date_range():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
    )

    assert (
        extractor.parse_distance_tiers(
            "Week starting: 2026-03-02\nT1: 5, T2: 2, T3: 1",
            start=date(2026, 3, 9),
            end=date(2026, 3, 15),
        )
        == {}
    )


def test_keeps_a_weekly_summary_that_overlaps_the_requested_range():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
    )

    assert extractor.parse_distance_tiers(
        "Week starting: 2026-03-02\nT1: 5, T2: 2, T3: 1",
        start=date(2026, 3, 5),
        end=date(2026, 3, 10),
    ) == {date(2026, 3, 2): (5, 2, 1)}


def test_extracts_fliits_html_report_distance_tiers():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
    )

    html = """
    <p>Tus pedidos largos de esta semana, del 27/07/2026 al 02/08/2026:</p>
    <table>
      <tr><td>Pedidos &gt;5.5 km</td><td>1.00€</td><td>5</td></tr>
      <tr><td>Pedidos &gt;7.5 km</td><td>2.00€</td><td>7</td></tr>
      <tr><td>Pedidos &gt;13.0 km</td><td>3.00€</td><td>1</td></tr>
    </table>
    """

    assert extractor.parse_distance_tiers(html) == {date(2026, 7, 27): (5, 7, 1)}


def _daily_report_html(tier_rows):
    rows = "".join(
        f"""<tr><td>
          <div>Bonus distancia &gt;{threshold} km</div>
          <div>{detail}</div>
        </td><td> {points} </td></tr>"""
        for threshold, detail, points in tier_rows
    )
    return f"""
    <h2>Reto Semanal</h2><p>126 pedidos</p>
    <p>Reto del 23/11 al 29/11</p>
    <p>100 pedidos 100€ 115 pedidos 125€ 130 pedidos 150€</p>
    <h3>¿Cómo se cuentan tus pedidos?</h3>
    <table>
      <tr><td><div>Pedidos entregados</div><div>104 pedidos</div></td><td>+104</td></tr>
      {rows}
      <tr><td>Total</td><td>126 pedidos</td></tr>
    </table>
    """


def test_extracts_cumulative_tiers_from_daily_report_format():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    html = _daily_report_html(
        [
            ("7.0", "11 pedidos con multiplicador x2", "+11.0"),
            ("9.0", "5 pedidos con multiplicador x2", "+5.0"),
            ("14.5", "1 pedido con multiplicador x3", "+2.0"),
        ]
    )

    assert extractor.parse_distance_tiers(
        html, start=date(2026, 11, 17), end=date(2026, 11, 30)
    ) == {date(2026, 11, 23): (11, 5, 1)}


def test_daily_report_tiers_without_orders_count_as_zero():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    html = _daily_report_html(
        [
            ("7.0", "1 pedido con multiplicador x2", "+1.0"),
            ("9.0", "Multiplicador x2", "— aún sin pedidos —"),
            ("14.5", "Multiplicador x3", "— aún sin pedidos —"),
        ]
    )

    assert extractor.parse_distance_tiers(
        html, start=date(2026, 11, 17), end=date(2026, 11, 30)
    ) == {date(2026, 11, 23): (1, 0, 0)}


def test_daily_report_with_unexpected_tier_count_is_not_extracted():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    html = _daily_report_html(
        [
            ("7.0", "11 pedidos con multiplicador x2", "+11.0"),
            ("9.0", "5 pedidos con multiplicador x2", "+5.0"),
        ]
    )

    assert (
        extractor.parse_distance_tiers(
            html, start=date(2026, 11, 17), end=date(2026, 11, 30)
        )
        == {}
    )


def test_extracts_html_report_with_comma_decimal_thresholds():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
    )
    html = """
    <p>Informe del 27/07/2026 al 02/08/2026</p>
    <table>
      <tr><td>Pedidos &gt; 5,5 km</td><td>5</td></tr>
      <tr><td>Pedidos &gt; 7,5 km</td><td>7</td></tr>
      <tr><td>Pedidos &gt; 13,0 km</td><td>1</td></tr>
    </table>
    """

    assert extractor.parse_distance_tiers(html) == {date(2026, 7, 27): (5, 7, 1)}


def test_extracts_exactly_three_weekly_target_tiers_from_visible_html():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    html = """
    <section><h2>Reto Semanal</h2><strong>142 pedidos</strong>
      <p>Reto del 27/07 al 02/08</p>
      <div><b>95 pedidos</b><span>Te faltan 9 pedidos</span><strong>100€</strong></div>
      <div><b>110 pedidos</b><strong>125€</strong></div>
      <div><b>125 pedidos</b><span>Te faltan 39 pedidos</span><strong>150€</strong></div>
    </section>
    <section><h2>Tus pedidos largos</h2><p>Pedidos &gt; 5,5 km 1€ 5</p></section>
    """

    assert extractor.parse_target_tiers(
        html, start=date(2026, 7, 20), end=date(2026, 8, 2)
    ) == {
        date(2026, 7, 27): (
            (95, Decimal("100")),
            (110, Decimal("125")),
            (125, Decimal("150")),
        )
    }


def test_target_tiers_resolve_omitted_year_across_new_year():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    body = (
        "Reto Semanal 20 pedidos Reto del 29/12 al 04/01 "
        "10 pedidos 20€ 15 pedidos 30€ 20 pedidos 40€"
    )

    assert extractor.parse_target_tiers(
        body, start=date(2026, 12, 25), end=date(2027, 1, 5)
    ) == {
        date(2026, 12, 29): (
            (10, Decimal("20")),
            (15, Decimal("30")),
            (20, Decimal("40")),
        )
    }


def test_incomplete_or_ambiguous_target_report_is_not_extracted():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )
    incomplete = "Reto Semanal Reto del 27/07 al 02/08 95 pedidos 100€ 110 pedidos 125€"
    ambiguous = (
        "Reto Semanal Reto del 27/07 al 02/08 95 pedidos 100€ 110 pedidos 125€ "
        "125 pedidos 150€ 140 pedidos 175€"
    )

    assert (
        extractor.parse_target_tiers(
            incomplete, start=date(2026, 7, 20), end=date(2026, 8, 2)
        )
        == {}
    )
    assert (
        extractor.parse_target_tiers(
            ambiguous, start=date(2026, 7, 20), end=date(2026, 8, 2)
        )
        == {}
    )


class FakeIMAPClient:
    def __init__(self, messages):
        self.messages = messages
        self.search_criteria = None
        self.fetch_queries = []

    def login(self, username, password):
        return "OK", []

    def select(self, mailbox):
        return "OK", []

    def search(self, charset, criteria):
        self.search_criteria = criteria
        return "OK", [b" ".join(self.messages)]

    def fetch(self, message_id, query):
        self.fetch_queries.append(query)
        return "OK", [(b"metadata", self.messages[message_id])]

    def logout(self):
        return "OK", []


def _weekly_message(
    *, subject, sender, week_start, tiers, authenticated_domain="fliits.com"
):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["Authentication-Results"] = (
        "mx.google.com; "
        f"dkim=pass header.i=@{authenticated_domain}; "
        f"dmarc=pass header.from={authenticated_domain}"
    )
    message.set_content(
        f"Week starting: {week_start}\nT1: {tiers[0]}, T2: {tiers[1]}, T3: {tiers[2]}"
    )
    return message.as_bytes()


def _target_message(*, body, authenticated_domain="fliits.com"):
    message = EmailMessage()
    message["Subject"] = "Informe de rendimiento FLiiTS"
    message["From"] = "FLiiTS <reports@fliits.com>"
    message["Authentication-Results"] = (
        "mx.google.com; "
        f"dkim=pass header.i=@{authenticated_domain}; "
        f"dmarc=pass header.from={authenticated_domain}"
    )
    message.set_content("HTML report attached")
    message.add_alternative(body, subtype="html")
    return message.as_bytes()


def test_rejects_message_with_ambiguous_duplicate_authentication_results():
    from nomina.core.services.email_parser import _message_authenticates_sender

    message = EmailMessage()
    message["From"] = "FLiiTS <reports@fliits.com>"
    message["Authentication-Results"] = (
        "mx.google.com; dkim=fail header.i=@fliits.com; "
        "dmarc=fail header.from=fliits.com"
    )
    message["Authentication-Results"] = (
        "mx.google.com; dkim=pass header.i=@fliits.com; "
        "dmarc=pass header.from=fliits.com"
    )

    assert (
        _message_authenticates_sender(
            message,
            from_header=message["From"],
            allowed_domain="fliits.com",
            trusted_authserv_id="mx.google.com",
        )
        is False
    )


def test_fetch_uses_peek_decodes_headers_and_collects_all_reports():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    raw_messages = {
        b"1": _weekly_message(
            subject="Informe de rendimiento FLiiTS",
            sender="FLiiTS <reports@fliits.com>",
            week_start="2026-07-20",
            tiers=(1, 2, 3),
        ),
        b"2": _weekly_message(
            subject="Rendimiento semanal",
            sender="=?utf-8?q?FL=C3=ADiTS?= <reports@mailer.fliits.com>",
            week_start="2026-07-27",
            tiers=(4, 5, 6),
        ),
        b"3": _weekly_message(
            subject="Informe de rendimiento FLiiTS",
            sender="Forged report <spoofed@fliits.com>",
            week_start="2026-07-27",
            tiers=(99, 99, 99),
            authenticated_domain="google.com",
        ),
    }
    fake_client = FakeIMAPClient(raw_messages)
    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )

    with patch(
        "nomina.core.services.email_parser.imaplib.IMAP4_SSL",
        return_value=fake_client,
    ):
        result = extractor.fetch_distance_tiers(date(2026, 7, 20), date(2026, 8, 2))

    assert result == {
        date(2026, 7, 20): (1, 2, 3),
        date(2026, 7, 27): (4, 5, 6),
    }
    assert 'SINCE "20-Jul-2026"' in fake_client.search_criteria
    assert 'FROM "@fliits.com"' in fake_client.search_criteria
    assert "Rendimiento" in fake_client.search_criteria
    assert fake_client.fetch_queries == [
        "(BODY.PEEK[])",
        "(BODY.PEEK[])",
        "(BODY.PEEK[])",
    ]


def test_fetch_weekly_report_keeps_latest_authenticated_complete_target():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    old = (
        "<h2>Reto Semanal</h2><p>Reto del 27/07 al 02/08</p>"
        "<p>90 pedidos 90€</p><p>105 pedidos 110€</p><p>120 pedidos 130€</p>"
    )
    latest = (
        "<h2>Reto Semanal</h2><p>142 pedidos</p><p>Reto del 27/07 al 02/08</p>"
        "<p>95 pedidos 100€</p><p>110 pedidos 125€</p><p>125 pedidos 150€</p>"
    )
    raw_messages = {
        b"1": _target_message(body=old),
        b"2": _target_message(body=latest),
        b"3": _target_message(body=latest, authenticated_domain="google.com"),
    }
    fake_client = FakeIMAPClient(raw_messages)
    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )

    with patch(
        "nomina.core.services.email_parser.imaplib.IMAP4_SSL",
        return_value=fake_client,
    ):
        report = extractor.fetch_weekly_report(date(2026, 7, 20), date(2026, 8, 2))

    assert report.target_tiers == {
        date(2026, 7, 27): (
            (95, Decimal("100")),
            (110, Decimal("125")),
            (125, Decimal("150")),
        )
    }


def test_fetch_raises_when_all_authenticated_candidate_reports_are_malformed():
    from nomina.core.services.email_parser import (
        EmailReportParseError,
        IMAPEmailDistanceExtractor,
    )

    fake_client = FakeIMAPClient({b"1": _target_message(body="<p>Unexpected</p>")})
    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test", username="rider@example.test", password="secret"
    )

    with (
        patch(
            "nomina.core.services.email_parser.imaplib.IMAP4_SSL",
            return_value=fake_client,
        ),
        pytest.raises(EmailReportParseError, match="no recognizable report data"),
    ):
        extractor.fetch_weekly_report(date(2026, 7, 20), date(2026, 8, 2))


def test_fetch_distinguishes_explicitly_empty_email_report_and_sets_timeout():
    from nomina.core.services.email_parser import IMAPEmailDistanceExtractor

    fake_client = FakeIMAPClient({b"1": _target_message(body="<p>No hay datos</p>")})
    extractor = IMAPEmailDistanceExtractor(
        host="imap.example.test",
        username="rider@example.test",
        password="secret",
        timeout=12.5,
    )

    with patch(
        "nomina.core.services.email_parser.imaplib.IMAP4_SSL",
        return_value=fake_client,
    ) as open_imap:
        report = extractor.fetch_weekly_report(date(2026, 7, 20), date(2026, 8, 2))

    assert report.distance_tiers == {}
    assert report.target_tiers == {}
    open_imap.assert_called_once_with("imap.example.test", 993, timeout=12.5)
