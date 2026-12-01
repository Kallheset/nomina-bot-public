from __future__ import annotations

import email
import html
import imaplib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr

from bs4 import BeautifulSoup

_WEEK_START_PATTERN = re.compile(
    r"week\s+starting\s*:\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE
)
_TIER_PATTERN = re.compile(
    r"T1\s*:\s*(\d+)\s*,?\s*T2\s*:\s*(\d+)\s*,?\s*T3\s*:\s*(\d+)",
    re.IGNORECASE,
)
_WEEK_RANGE_PATTERN = re.compile(
    r"del\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+al\s+"
    r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?",
    re.IGNORECASE,
)
_DAILY_TIER_PATTERN = re.compile(
    r"Bonus\s+distancia\s*>\s*\d+(?:[.,]\d+)?\s*km\s+"
    r"(?:(\d+)\s+pedidos?\s+con\s+multiplicador|Multiplicador)",
    re.IGNORECASE,
)
_TARGET_TIER_PATTERN = re.compile(
    r"(\d+)\s+pedidos\s+"
    r"(?:Te\s+faltan\s+\d+\s+pedidos\s+)?"
    r"(\d+(?:[.,]\d{1,2})?)\s*€",
    re.IGNORECASE,
)


TargetTiers = tuple[tuple[int, Decimal], tuple[int, Decimal], tuple[int, Decimal]]


@dataclass
class WeeklyEmailReport:
    distance_tiers: dict[date, tuple[int, int, int]] = field(default_factory=dict)
    target_tiers: dict[date, TargetTiers] = field(default_factory=dict)


class EmailReportParseError(RuntimeError):
    """Raised when candidate FLiiTS emails contain no recognizable report data."""


class IMAPEmailDistanceExtractor:
    """Retrieve and parse weekly distance-tier summaries from an IMAP mailbox."""

    def __init__(
        self,
        *,
        host: str,
        username: str,
        password: str,
        port: int = 993,
        timeout: float = 30.0,
        allowed_sender_domain: str = "fliits.com",
        trusted_authserv_id: str = "mx.google.com",
    ):
        self.host = host
        self.username = username
        self.password = password
        self.port = port
        self.timeout = timeout
        self.allowed_sender_domain = allowed_sender_domain.strip().lower()
        self.trusted_authserv_id = trusted_authserv_id.strip().lower()

    def parse_distance_tiers(
        self, body: str, *, start: date | None = None, end: date | None = None
    ) -> dict[date, tuple[int, int, int]]:
        week_match = _WEEK_START_PATTERN.search(body)
        tier_match = _TIER_PATTERN.search(body)
        if week_match is not None and tier_match is not None:
            week_start = date.fromisoformat(week_match.group(1))
            week_end = week_start + timedelta(days=6)
            if (start is not None and week_end < start) or (
                end is not None and week_start > end
            ):
                return {}
            return {week_start: tuple(int(value) for value in tier_match.groups())}

        # Support FLiiTS Spanish HTML performance report format
        week_range_match = _WEEK_RANGE_PATTERN.search(_visible_text(body))
        if week_range_match is None:
            return {}

        week_start = _resolve_week_start(week_range_match, start=start, end=end)
        if week_start is None:
            return {}

        week_end = week_start + timedelta(days=6)
        if (start is not None and week_end < start) or (
            end is not None and week_start > end
        ):
            return {}

        # Daily "Reporte FLiiTS" format (since Nov 2026): cumulative weekly counts
        # per tier, e.g. "Bonus distancia >7.0 km 11 pedidos con multiplicador x2"
        # or "Bonus distancia >9.0 km Multiplicador x2 — aún sin pedidos —".
        daily_tiers = _DAILY_TIER_PATTERN.findall(_visible_text(body))
        if daily_tiers:
            if len(daily_tiers) != 3:
                return {}
            t1, t2, t3 = (int(count or 0) for count in daily_tiers)
            return {week_start: (t1, t2, t3)}

        t1_match = re.search(
            r"Pedidos\s*(?:>|&gt;)\s*5[.,]5\s*km.*?<td[^>]*>\s*(\d+)\s*</td>",
            body,
            re.IGNORECASE | re.DOTALL,
        )
        t2_match = re.search(
            r"Pedidos\s*(?:>|&gt;)\s*7[.,]5\s*km.*?<td[^>]*>\s*(\d+)\s*</td>",
            body,
            re.IGNORECASE | re.DOTALL,
        )
        t3_match = re.search(
            r"Pedidos\s*(?:>|&gt;)\s*13[.,]0\s*km.*?<td[^>]*>\s*(\d+)\s*</td>",
            body,
            re.IGNORECASE | re.DOTALL,
        )

        if t1_match is None and t2_match is None and t3_match is None:
            return {}

        t1 = int(t1_match.group(1)) if t1_match else 0
        t2 = int(t2_match.group(1)) if t2_match else 0
        t3 = int(t3_match.group(1)) if t3_match else 0

        return {week_start: (t1, t2, t3)}

    def parse_target_tiers(
        self, body: str, *, start: date | None = None, end: date | None = None
    ) -> dict[date, TargetTiers]:
        visible = _visible_text(body)
        section_match = re.search(r"Reto\s+Semanal", visible, re.IGNORECASE)
        if section_match is None:
            return {}
        range_match = _WEEK_RANGE_PATTERN.search(visible, section_match.end())
        if range_match is None:
            return {}
        week_start = _resolve_week_start(range_match, start=start, end=end)
        if week_start is None:
            return {}
        week_end = week_start + timedelta(days=6)
        if (start is not None and week_end < start) or (
            end is not None and week_start > end
        ):
            return {}

        target_section = visible[range_match.end() :]
        target_section = re.split(
            r"(?:Tus\s+pedidos\s+largos|Pedidos\s+largos|Bonus\s+por\s+distancia|"
            r"Bonificaci[oó]n\s+por\s+distancia)",
            target_section,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        pairs = [
            (int(orders), Decimal(prize.replace(",", ".")))
            for orders, prize in _TARGET_TIER_PATTERN.findall(target_section)
        ]
        if len(pairs) != 3:
            return {}
        if any(
            current[0] >= following[0] or current[1] >= following[1]
            for current, following in zip(pairs, pairs[1:])
        ):
            return {}
        return {week_start: (pairs[0], pairs[1], pairs[2])}

    def parse_weekly_report(
        self, body: str, *, start: date | None = None, end: date | None = None
    ) -> WeeklyEmailReport:
        return WeeklyEmailReport(
            distance_tiers=self.parse_distance_tiers(body, start=start, end=end),
            target_tiers=self.parse_target_tiers(body, start=start, end=end),
        )

    def fetch_distance_tiers(
        self, start: date, end: date
    ) -> dict[date, tuple[int, int, int]]:
        return self.fetch_weekly_report(start, end).distance_tiers

    def fetch_weekly_report(self, start: date, end: date) -> WeeklyEmailReport:
        client = imaplib.IMAP4_SSL(self.host, self.port, timeout=self.timeout)
        try:
            client.login(self.username, self.password)
            status, _ = client.select("INBOX")
            if status != "OK":
                raise RuntimeError("Unable to select IMAP inbox")

            since = start.strftime("%d-%b-%Y")
            status, message_ids = client.search(
                None,
                f'(SINCE "{since}" (FROM "@{self.allowed_sender_domain}" '
                '(OR SUBJECT "FLiiTS" '
                '(OR SUBJECT "Informe" SUBJECT "Rendimiento"))))',
            )
            if status != "OK" or not message_ids or not message_ids[0]:
                return WeeklyEmailReport()

            ids = message_ids[0].split()
            report = WeeklyEmailReport()
            candidate_reports = 0
            valid_reports = 0
            for message_id in reversed(ids):
                status, payload = client.fetch(message_id, "(BODY.PEEK[])")
                if status != "OK" or not payload:
                    continue
                raw_message = next(
                    (
                        item[1]
                        for item in payload
                        if isinstance(item, tuple) and isinstance(item[1], bytes)
                    ),
                    None,
                )
                if raw_message is None:
                    continue
                message = email.message_from_bytes(raw_message)
                subject = _decode_mime_header(message.get("Subject", ""))
                from_header = _decode_mime_header(message.get("From", ""))
                if not _message_authenticates_sender(
                    message,
                    from_header=from_header,
                    allowed_domain=self.allowed_sender_domain,
                    trusted_authserv_id=self.trusted_authserv_id,
                ) or not any(
                    marker in subject.lower()
                    for marker in ["fliits", "informe", "rendimiento"]
                ):
                    continue
                candidate_reports += 1
                body = _message_body(message)
                unbounded = self.parse_weekly_report(body)
                if unbounded.distance_tiers or unbounded.target_tiers:
                    valid_reports += 1
                elif _is_explicitly_empty_report(body):
                    valid_reports += 1
                extracted = self.parse_weekly_report(body, start=start, end=end)
                for week_start, counts in extracted.distance_tiers.items():
                    report.distance_tiers.setdefault(week_start, counts)
                for week_start, target_tiers in extracted.target_tiers.items():
                    report.target_tiers.setdefault(week_start, target_tiers)
            if candidate_reports and valid_reports == 0:
                raise EmailReportParseError(
                    "Authenticated FLiiTS emails contained no recognizable report data"
                )
            return report
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass


def _decode_mime_header(value: str) -> str:
    return str(make_header(decode_header(value)))


def _sender_domain_matches(from_header: str, *, allowed_domain: str) -> bool:
    sender_address = parseaddr(from_header)[1].strip().lower()
    if "@" not in sender_address or not allowed_domain:
        return False
    sender_domain = sender_address.rsplit("@", 1)[1]
    return _domain_matches(sender_domain, allowed_domain=allowed_domain)


def _message_authenticates_sender(
    message: Message,
    *,
    from_header: str,
    allowed_domain: str,
    trusted_authserv_id: str,
) -> bool:
    if not _sender_domain_matches(from_header, allowed_domain=allowed_domain):
        return False

    result_headers = message.get_all("Authentication-Results", [])
    if len(result_headers) != 1:
        return False
    segments = result_headers[0].split(";")
    if not segments or segments[0].strip().lower() != trusted_authserv_id:
        return False
    for segment in segments[1:]:
        if re.search(r"\bdkim=pass\b", segment, re.IGNORECASE):
            signer_match = re.search(
                r"header\.(?:i|d)=@?([a-z0-9.-]+)", segment, re.IGNORECASE
            )
            if signer_match and _domain_matches(
                signer_match.group(1), allowed_domain=allowed_domain
            ):
                return True
        if re.search(r"\bdmarc=pass\b", segment, re.IGNORECASE):
            from_match = re.search(
                r"header\.from=([a-z0-9.-]+)", segment, re.IGNORECASE
            )
            if from_match and _domain_matches(
                from_match.group(1), allowed_domain=allowed_domain
            ):
                return True
    return False


def _domain_matches(domain: str, *, allowed_domain: str) -> bool:
    normalized_domain = domain.strip().lower().rstrip(".")
    normalized_allowed = allowed_domain.strip().lower().rstrip(".")
    return bool(normalized_allowed) and (
        normalized_domain == normalized_allowed
        or normalized_domain.endswith(f".{normalized_allowed}")
    )


def _message_body(message: Message) -> str:
    if message.is_multipart():
        parts = message.walk()
    else:
        parts = [message]

    text_parts = []
    for part in parts:
        if part.get_content_type() not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        text_parts.append(
            payload.decode(part.get_content_charset() or "utf-8", "replace")
        )
    return "\n".join(text_parts)


def _visible_text(body: str) -> str:
    text = BeautifulSoup(body, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _is_explicitly_empty_report(body: str) -> bool:
    visible = _visible_text(body).lower()
    return any(
        marker in visible
        for marker in ("no hay datos", "sin datos", "no data available")
    )


def _resolve_week_start(
    match: re.Match[str], *, start: date | None, end: date | None
) -> date | None:
    start_day, start_month = int(match.group(1)), int(match.group(2))
    end_day, end_month = int(match.group(4)), int(match.group(5))
    explicit_start_year = int(match.group(3)) if match.group(3) else None
    explicit_end_year = int(match.group(6)) if match.group(6) else None

    if explicit_start_year is not None:
        candidate_years = [explicit_start_year]
    elif start is not None and end is not None:
        candidate_years = range(start.year - 1, end.year + 2)
    elif start is not None:
        candidate_years = range(start.year - 1, start.year + 2)
    elif end is not None:
        candidate_years = range(end.year - 1, end.year + 2)
    else:
        candidate_years = [date.today().year]

    candidates: list[date] = []
    for candidate_year in candidate_years:
        end_year = explicit_end_year or candidate_year
        if explicit_end_year is None and (end_month, end_day) < (
            start_month,
            start_day,
        ):
            end_year += 1
        try:
            candidate_start = date(candidate_year, start_month, start_day)
            candidate_end = date(end_year, end_month, end_day)
        except ValueError:
            continue
        if candidate_end - candidate_start != timedelta(days=6):
            continue
        if start is not None and candidate_end < start:
            continue
        if end is not None and candidate_start > end:
            continue
        candidates.append(candidate_start)

    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        return None
    authority = end or start
    if authority is None:
        return candidates[0]
    return min(candidates, key=lambda candidate: abs((candidate - authority).days))
