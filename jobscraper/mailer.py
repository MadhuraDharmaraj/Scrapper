"""HTML email with the workbook attached, sent over SMTP (Gmail SSL by default)."""
from __future__ import annotations

import html
import re
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

from .models import Job

CSS = ("font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#1a1a1a")
TH = "background:#1F3864;color:#fff;text-align:left;padding:6px 8px;font-size:12px"
TD = "padding:5px 8px;border-bottom:1px solid #e5e5e5;vertical-align:top"
# Gmail clips any message whose HTML is over 102 KB and hides the rest behind "View entire message".
GMAIL_CLIP_BYTES = 95_000
# Claude-link lengths tried in turn until the email fits; 0 = Apply link only (full links stay in the workbook).
EMAIL_LINK_STEPS = (1500, 1000, 600, 0)


def _a(url: str, text: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>' if url else ""


def job_table(jobs: list[Job], limit: int, link_len: int = 1500) -> str:
    if not jobs:
        return "<p>None this time.</p>"
    rows = []
    for j in jobs[:limit]:
        spons = j.sponsorship_posting if j.sponsorship_posting == "Yes" else (j.employer_register or j.sponsorship_posting)
        claude = (_a(j.tailor_link(link_len), "Tailor CV"), _a(j.assist_apply_link(link_len), "Apply with Claude")) if link_len else ()
        links = " · ".join(x for x in (_a(j.best_link, "Apply"), *claude) if x)
        new = '<b style="color:#2e7d32">NEW</b> ' if not j.emailed else ""
        rows.append(f"<tr><td style='{TD}'>{new}{html.escape(j.title)}</td><td style='{TD}'>{html.escape(j.company)}</td>"
                    f"<td style='{TD}'>{html.escape(j.location)}</td><td style='{TD}'>{html.escape(j.posted or '')}</td>"
                    f"<td style='{TD}'>{html.escape(spons or '')}</td><td style='{TD}'>{links}</td></tr>")
    more = f"<p>…and {len(jobs) - limit} more in the attached workbook.</p>" if len(jobs) > limit else ""
    head = "".join(f"<th style='{TH}'>{h}</th>" for h in ("Job", "Company", "Location", "Posted", "Sponsorship", "Links"))
    return f"<table style='border-collapse:collapse;width:100%'><tr>{head}</tr>{''.join(rows)}</table>{more}"


def build_html(subject: str, new: list[Job], all_jobs: list[Job], startups: list[dict],
               hackathons: list[dict], health: list[str], counts: dict, top: int = 25) -> str:
    """The digest, kept under Gmail's clipping size by shortening the Claude links if needed."""
    body = ""
    for n in EMAIL_LINK_STEPS:
        body = _build_html(subject, new, all_jobs, startups, hackathons, health, counts, top, n)
        if len(body.encode("utf-8")) <= GMAIL_CLIP_BYTES:
            break
    return body


def _build_html(subject: str, new: list[Job], all_jobs: list[Job], startups: list[dict],
                hackathons: list[dict], health: list[str], counts: dict, top: int, link_len: int) -> str:
    parts = [f"<div style='{CSS}'><h2 style='margin:0 0 8px'>{html.escape(subject)}</h2>",
             "<p>New jobs have <b>Apply</b>, <b>Tailor CV</b> and <b>Apply with Claude</b> links. The full list, "
             "with every column and every link, is in the attached workbook (opens in Excel or Google Sheets).</p>",
             "<h3>New jobs</h3>", job_table(new, top, link_len)]
    for title, sub in (("Remote jobs", [j for j in all_jobs if j.remote]),
                       ("Graduate schemes", [j for j in all_jobs if j.is_grad]),
                       ("Internships", [j for j in all_jobs if j.is_intern]),
                       ("Public-sector jobs", [j for j in all_jobs if j.is_gov])):
        if sub:
            parts += [f"<h3>{title}</h3>", job_table(sub, 10, 0)]
    if startups:
        items = "".join(f"<li>{html.escape(s['firm'])}: {_a(s.get('link', ''), s['title'])} ({html.escape(s.get('location', ''))})</li>"
                        for s in startups[:15])
        parts.append(f"<h3>Startups &amp; boutiques</h3><ul>{items}</ul>")
    if hackathons:
        items = "".join(f"<li>{_a(h.get('url', ''), h['name'])}: {html.escape(str(h.get('focus', '')))}</li>"
                        for h in hackathons[:10])
        parts.append(f"<h3>Competitions</h3><ul>{items}</ul>")
    if health:
        parts.append("<h3>Run health</h3><ul>" + "".join(f"<li>{html.escape(h)}</li>" for h in health[:15]) + "</ul>")
    foot = " · ".join(f"{html.escape(k)}: {v}" for k, v in sorted(counts.items()))
    parts.append(f"<p style='color:#777;font-size:11px;margin-top:20px'>Found per source: {foot}</p></div>")
    return "".join(parts)


def _clean_secret(v: str) -> str:
    # Google shows app passwords in groups; copies can carry normal or non-breaking spaces
    return re.sub(r"\s+", "", v or "", flags=re.UNICODE)


def _send_once(host: str, port: int, user: str, pwd: str, msg: EmailMessage) -> None:
    stage = "connect"
    try:
        if port == 465:
            s = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60)
        else:
            s = smtplib.SMTP(host, port, timeout=60)
            s.ehlo()
            stage = "starttls"
            s.starttls(context=ssl.create_default_context())
            s.ehlo()
        with s:
            stage = "login"
            s.login(user, pwd)
            stage = "send"
            s.send_message(msg)
    except Exception as e:
        raise RuntimeError(f"SMTP {host}:{port} failed at {stage}: {type(e).__name__}: {str(e)[:200]}") from e


def send(subject: str, body_html: str, attachment: Path | None = None, retries: int = 3) -> None:
    user = _clean_secret(os.environ.get("GMAIL_USER", ""))
    pwd = _clean_secret(os.environ.get("GMAIL_APP_PASSWORD", ""))
    to = _clean_secret(os.environ.get("MAIL_TO", "")) or user
    if not user or not pwd:
        raise RuntimeError("GMAIL_USER and GMAIL_APP_PASSWORD must be set to send email")
    if "@" not in user:
        raise RuntimeError("GMAIL_USER must be the full sending address, e.g. name@gmail.com")
    if len(pwd) != 16 and os.environ.get("SMTP_HOST", "smtp.gmail.com") == "smtp.gmail.com":
        print(f"Warning: GMAIL_APP_PASSWORD has {len(pwd)} characters after removing spaces; "
              "a Gmail app password has 16. Make sure it is an app password, not the account password.")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    ports = [int(os.environ["SMTP_PORT"])] if os.environ.get("SMTP_PORT") else [465, 587]
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content("This email is best viewed as HTML. The workbook is attached.")
    msg.add_alternative(body_html, subtype="html")
    if attachment:
        msg.add_attachment(attachment.read_bytes(), maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename=attachment.name)
    delay = 10
    errors = []
    for attempt in range(1, retries + 1):
        for port in ports:
            try:
                _send_once(host, port, user, pwd, msg)
                print(f"Email sent through {host}:{port}")
                return
            except RuntimeError as e:
                errors.append(str(e))
                print(str(e))
                if "SMTPAuthenticationError" in str(e):
                    raise RuntimeError(
                        "Gmail rejected the login. Check that GMAIL_USER is the sending address and "
                        "GMAIL_APP_PASSWORD is a 16-character app password for that same account. " + str(e))
        if attempt < retries:
            time.sleep(delay)
            delay *= 3
    raise RuntimeError(" | ".join(errors[-2:]))


if __name__ == "__main__":
    # python -m jobscraper.mailer test  -> sends a one-line test email
    import sys
    if sys.argv[1:2] == ["test"]:
        send("Job scraper test email", "<p>The job scraper can send email.</p>")
        print("Test email sent")
