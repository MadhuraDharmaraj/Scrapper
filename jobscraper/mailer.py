"""HTML email with the workbook attached, sent over SMTP (Gmail SSL by default)."""
from __future__ import annotations

import html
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


def _a(url: str, text: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>' if url else ""


def job_table(jobs: list[Job], limit: int) -> str:
    if not jobs:
        return "<p>None this time.</p>"
    rows = []
    for j in jobs[:limit]:
        spons = j.sponsorship_posting if j.sponsorship_posting == "Yes" else (j.employer_register or j.sponsorship_posting)
        links = " · ".join(x for x in (_a(j.best_link, "Apply"), _a(j.tailor_link(), "Tailor CV"),
                                       _a(j.assist_apply_link(), "Apply with Claude")) if x)
        new = '<b style="color:#2e7d32">NEW</b> ' if not j.emailed else ""
        rows.append(f"<tr><td style='{TD}'>{new}{html.escape(j.title)}</td><td style='{TD}'>{html.escape(j.company)}</td>"
                    f"<td style='{TD}'>{html.escape(j.location)}</td><td style='{TD}'>{html.escape(j.posted or '')}</td>"
                    f"<td style='{TD}'>{html.escape(spons or '')}</td><td style='{TD}'>{links}</td></tr>")
    more = f"<p>…and {len(jobs) - limit} more in the attached workbook.</p>" if len(jobs) > limit else ""
    head = "".join(f"<th style='{TH}'>{h}</th>" for h in ("Job", "Company", "Location", "Posted", "Sponsorship", "Links"))
    return f"<table style='border-collapse:collapse;width:100%'><tr>{head}</tr>{''.join(rows)}</table>{more}"


def build_html(subject: str, new: list[Job], all_jobs: list[Job], startups: list[dict],
               hackathons: list[dict], health: list[str], counts: dict, top: int = 25) -> str:
    parts = [f"<div style='{CSS}'><h2 style='margin:0 0 8px'>{html.escape(subject)}</h2>",
             "<p>Each job has <b>Apply</b>, <b>Tailor CV</b> and <b>Apply with Claude</b> links. The full list, "
             "with every column, is in the attached workbook (opens in Excel or Google Sheets).</p>",
             "<h3>New jobs</h3>", job_table(new, top)]
    for title, sub in (("Remote jobs", [j for j in all_jobs if j.remote]),
                       ("Graduate schemes", [j for j in all_jobs if j.is_grad]),
                       ("Internships", [j for j in all_jobs if j.is_intern]),
                       ("Public-sector jobs", [j for j in all_jobs if j.is_gov])):
        if sub:
            parts += [f"<h3>{title}</h3>", job_table(sub, 10)]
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


def send(subject: str, body_html: str, attachment: Path | None = None, retries: int = 3) -> None:
    user = os.environ.get("GMAIL_USER", "").strip()
    pwd = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = os.environ.get("MAIL_TO", "").strip() or user
    if not user or not pwd:
        raise RuntimeError("GMAIL_USER and GMAIL_APP_PASSWORD must be set to send email")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content("This email is best viewed as HTML. The workbook is attached.")
    msg.add_alternative(body_html, subtype="html")
    if attachment:
        msg.add_attachment(attachment.read_bytes(), maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename=attachment.name)
    delay = 10
    for attempt in range(1, retries + 1):
        try:
            if port == 465:
                with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60) as s:
                    s.login(user, pwd)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=60) as s:
                    s.starttls(context=ssl.create_default_context())
                    s.login(user, pwd)
                    s.send_message(msg)
            return
        except Exception:
            if attempt == retries:
                raise
            time.sleep(delay)
            delay *= 3
