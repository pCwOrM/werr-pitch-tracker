"""
WERR Pitch Tracker Transactional Mailer (SMTP_SSL + Mandatory BCC)
==================================================================
- Dispatches membership application notifications to `pcworm@pcworm.net`
  with one-click Approve / Reject links.
- Dispatches applicant confirmation and decision/API-key emails.
- ALWAYS includes `ask@answerr.me` in BCC (`to_addrs` envelope + Bcc header
  stripped cleanly by SMTP server) on every outgoing email.
"""

from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any, Dict, Optional


def _smtp_cfg() -> Dict[str, Any]:
    return {
        "host": os.getenv("SMTP_HOST", "mail.answerr.me").strip(),
        "port": int(os.getenv("SMTP_PORT", "465")),
        "user": os.getenv("SMTP_USER", "ask@answerr.me").strip(),
        "password": os.getenv("SMTP_PASSWORD", "").strip(),
        "from_name": os.getenv("MAIL_FROM_NAME", "WERR Pitch Tracker").strip(),
        "admin_to": os.getenv("MAIL_ADMIN_TO", "pcworm@pcworm.net").strip(),
        "bcc": os.getenv("MAIL_BCC", "ask@answerr.me").strip(),
    }


def _send_email(to_addr: str, subject: str, text_body: str, html_body: str, reply_to: Optional[str] = None) -> bool:
    c = _smtp_cfg()
    if not c["password"]:
        return False

    msg = EmailMessage()
    msg["From"] = formataddr((c["from_name"], c["user"]))
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="answerr.me")
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    recipients = [to_addr]
    if c["bcc"] and c["bcc"].lower() != to_addr.lower():
        recipients.append(c["bcc"])

    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(c["host"], c["port"], context=ctx, timeout=20) as smtp:
        smtp.login(c["user"], c["password"])
        smtp.send_message(msg, from_addr=c["user"], to_addrs=recipients)
    return True


def send_application_emails(user: Dict[str, Any], approve_url: str, reject_url: str) -> Dict[str, bool]:
    c = _smtp_cfg()
    name = user["name"]
    email = user["email"]
    use_case = user["use_case"]
    lang = user.get("lang", "tr")
    h_name = html.escape(str(name), quote=True)
    h_email = html.escape(str(email), quote=True)
    h_use = html.escape(str(use_case), quote=True)

    # 1. Admin notification with 1-click Approve / Reject links
    admin_subject = f"[WERR Pitch Tracker] Yeni Üyelik Başvurusu — {name} ({email})"
    admin_text = (
        f"Yeni WERR Pitch Tracker Pro Üyelik Başvurusu\n\n"
        f"Ad Soyad: {name}\n"
        f"E-posta: {email}\n"
        f"Kullanım Amacı: {use_case}\n\n"
        f"ONAYLA (API Key Gönder): {approve_url}\n"
        f"REDDET: {reject_url}\n"
    )
    admin_html = f"""
    <div style="font-family:Inter,Arial,sans-serif;max-width:580px;margin:0 auto;background:#0d1422;color:#e6edf7;padding:24px;border-radius:12px;border:1px solid #1e2c45;">
      <h2 style="margin:0 0 12px;color:#06b6d4;">Yeni Pro Üyelik Başvurusu</h2>
      <p style="margin:6px 0;"><strong>Ad Soyad:</strong> {h_name}</p>
      <p style="margin:6px 0;"><strong>E-posta:</strong> {h_email}</p>
      <p style="margin:6px 0;"><strong>Kullanım Amacı:</strong> {h_use}</p>
      <div style="margin-top:20px;display:flex;gap:12px;">
        <a href="{approve_url}" style="background:#10b981;color:#04101d;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:700;">Onayla &amp; API Key Gönder</a>
        <a href="{reject_url}" style="background:#f43f5e;color:#ffffff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:700;">Reddet</a>
      </div>
    </div>
    """

    # 2. Applicant confirmation email
    if lang == "tr":
        app_subject = "WERR Pitch Tracker Pro — Başvurunuz Alındı"
        app_text = (
            f"Merhaba {name},\n\n"
            "WERR Pitch Tracker Pro üyelik başvurunuz alındı ve incelemeye gönderildi.\n"
            "Onaylandığında kişisel API anahtarınız bu e-posta adresine gönderilecektir.\n\n"
            "WERR Technology"
        )
        app_html = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:560px;margin:0 auto;background:#0d1422;color:#e6edf7;padding:24px;border-radius:12px;border:1px solid #1e2c45;">
          <h2 style="margin:0 0 12px;color:#06b6d4;">Başvurunuz Alındı</h2>
          <p>Merhaba <strong>{h_name}</strong>,</p>
          <p>WERR Pitch Tracker Pro üyelik başvurunuz yönetici onayına iletildi. Onaylandığında kişisel API anahtarınız size e-posta ile gönderilecektir.</p>
          <p style="color:#8a9bb8;font-size:12px;">WERR Technology · tracker.werr.io</p>
        </div>
        """
    else:
        app_subject = "WERR Pitch Tracker Pro — Application Received"
        app_text = (
            f"Hello {name},\n\n"
            "Your WERR Pitch Tracker Pro membership application has been received.\n"
            "Once approved, your personal API key will be delivered to this email address.\n\n"
            "WERR Technology"
        )
        app_html = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:560px;margin:0 auto;background:#0d1422;color:#e6edf7;padding:24px;border-radius:12px;border:1px solid #1e2c45;">
          <h2 style="margin:0 0 12px;color:#06b6d4;">Application Received</h2>
          <p>Hello <strong>{h_name}</strong>,</p>
          <p>Your WERR Pitch Tracker Pro membership application has been forwarded for review. Once approved, your personal API key will be sent to this address.</p>
          <p style="color:#8a9bb8;font-size:12px;">WERR Technology · tracker.werr.io</p>
        </div>
        """

    admin_ok = False
    applicant_ok = False
    try:
        admin_ok = _send_email(c["admin_to"], admin_subject, admin_text, admin_html, reply_to=email)
    except Exception:
        admin_ok = False
    try:
        applicant_ok = _send_email(email, app_subject, app_text, app_html, reply_to=c["bcc"])
    except Exception:
        applicant_ok = False

    return {"admin_sent": admin_ok, "applicant_sent": applicant_ok}


def send_decision_email(user: Dict[str, Any], approved: bool, api_key: Optional[str]) -> bool:
    c = _smtp_cfg()
    name = user["name"]
    email = user["email"]
    lang = user.get("lang", "tr")

    if approved and api_key:
        if lang == "tr":
            subj = "WERR Pitch Tracker Pro — Üyeliğiniz Onaylandı (API Key)"
            txt = (
                f"Merhaba {name},\n\n"
                "WERR Pitch Tracker Pro üyeliğiniz onaylandı!\n\n"
                f"API Anahtarınız: {api_key}\n\n"
                "https://tracker.werr.io ve https://tracker.werr.io/cv.html üzerinden 'Pro Giriş / Başvur' butonuna tıklayıp bu anahtarla giriş yapabilirsiniz.\n"
                "Bu anahtarla 60fps OED Bridge, OpenVINO YOLOv8n ve kişisel 5 videoluk kütüphaneniz otomatik açılır.\n"
            )
            html = f"""
            <div style="font-family:Inter,Arial,sans-serif;max-width:580px;margin:0 auto;background:#0d1422;color:#e6edf7;padding:24px;border-radius:12px;border:1px solid #1e2c45;">
              <h2 style="margin:0 0 12px;color:#10b981;">Üyeliğiniz Onaylandı</h2>
              <p>Merhaba <strong>{name}</strong>,</p>
              <p>WERR Pitch Tracker Pro erişiminiz aktif edildi. Giriş yapmak için aşağıdaki API anahtarını kullanın:</p>
              <pre style="background:#070b12;border:1px solid #1e2c45;padding:12px;border-radius:8px;color:#67e8f9;font-size:14px;overflow-x:auto;">{api_key}</pre>
              <p>Giriş yaptığınızda <strong>60fps OED Bridge</strong>, <strong>OpenVINO YOLOv8n</strong> ve <strong>kişisel 5 videoluk CV kütüphaneniz</strong> otomatik aktif olur.</p>
              <a href="https://tracker.werr.io/" style="display:inline-block;margin-top:10px;background:#06b6d4;color:#04101d;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:700;">Tracker'ı Aç</a>
            </div>
            """
        else:
            subj = "WERR Pitch Tracker Pro — Membership Approved (API Key)"
            txt = (
                f"Hello {name},\n\n"
                "Your WERR Pitch Tracker Pro membership has been approved!\n\n"
                f"Your API Key: {api_key}\n\n"
                "Sign in via 'Pro Login / Apply' on https://tracker.werr.io to unlock 60fps OED Bridge, OpenVINO YOLOv8n, and your 5-video library.\n"
            )
            html = f"""
            <div style="font-family:Inter,Arial,sans-serif;max-width:580px;margin:0 auto;background:#0d1422;color:#e6edf7;padding:24px;border-radius:12px;border:1px solid #1e2c45;">
              <h2 style="margin:0 0 12px;color:#10b981;">Membership Approved</h2>
              <p>Hello <strong>{name}</strong>,</p>
              <p>Your WERR Pitch Tracker Pro access is now active. Use the API key below to sign in:</p>
              <pre style="background:#070b12;border:1px solid #1e2c45;padding:12px;border-radius:8px;color:#67e8f9;font-size:14px;overflow-x:auto;">{api_key}</pre>
              <a href="https://tracker.werr.io/" style="display:inline-block;margin-top:10px;background:#06b6d4;color:#04101d;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:700;">Open Tracker</a>
            </div>
            """
    else:
        subj = "WERR Pitch Tracker Pro — Başvuru Durumu" if lang == "tr" else "WERR Pitch Tracker Pro — Application Update"
        txt = f"Merhaba {name}, başvurunuz şu aşamada onaylanamadı." if lang == "tr" else f"Hello {name}, your application was not approved at this time."
        html = f"<p>{txt}</p>"

    try:
        return _send_email(email, subj, txt, html, reply_to=c["bcc"])
    except Exception:
        return False
