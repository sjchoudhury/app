"""
email_service.py — Email notifications for the Reconciliation System.

Setup (one-time):
  1. Use a Gmail account (recommend creating a dedicated one e.g. noreply@yourdomain.com)
  2. Enable 2FA on that Gmail account
  3. Go to Google Account → Security → App Passwords → create one for "Mail"
  4. Put those details in email_config.json (auto-created on first run)

Gmail App Password docs: https://support.google.com/accounts/answer/185833
"""

import smtplib
import json
import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent / "email_config.json"

DEFAULT_CONFIG = {
    "smtp_host":   "smtp.gmail.com",
    "smtp_port":   587,
    "sender_email": "your-noreply@gmail.com",
    "sender_name":  "FinRecon",
    "app_password": "your-gmail-app-password-here",
    "enabled":      False
}


def _load_config() -> dict:
    if not CONFIG_PATH.exists():
        with open(str(CONFIG_PATH), "w") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
        logger.info(f"Email config created at {CONFIG_PATH} — fill in credentials to enable email.")
    with open(str(CONFIG_PATH)) as f:
        return json.load(f)


def _send(to_email: str, subject: str, html_body: str) -> bool:
    cfg = _load_config()
    if not cfg.get("enabled"):
        logger.info(f"[Email disabled] Would send to {to_email}: {subject}")
        return True  # non-fatal

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = f"{cfg['sender_name']} <{cfg['sender_email']}>"
        msg["To"]      = to_email
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"]) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(cfg["sender_email"], cfg["app_password"])
            smtp.sendmail(cfg["sender_email"], to_email, msg.as_string())

        logger.info(f"Email sent to {to_email}: {subject}")
        return True
    except Exception as e:
        logger.warning(f"Email failed to {to_email}: {e}")
        return False


# ── Email Templates ───────────────────────────────────────────────────────────

def _base_template(content: str) -> str:
    return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; background:#0f1117; color:#e2e8f0; margin:0; padding:0; }}
  .wrap {{ max-width:560px; margin:40px auto; background:#1a1d27; border:1px solid #2a2d3e; border-radius:12px; overflow:hidden; }}
  .header {{ background:#1e213a; padding:24px 32px; border-bottom:1px solid #2a2d3e; }}
  .logo {{ font-size:18px; font-weight:700; color:#fff; letter-spacing:-0.5px; }}
  .logo span {{ color:#6366f1; }}
  .body {{ padding:28px 32px; }}
  h2 {{ margin:0 0 16px; font-size:18px; color:#fff; }}
  p {{ margin:0 0 14px; font-size:14px; color:#94a3b8; line-height:1.7; }}
  .cred-box {{ background:#0f1117; border:1px solid #2a2d3e; border-radius:8px; padding:16px 20px; margin:18px 0; }}
  .cred-row {{ display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px solid #1e213a; font-size:13px; }}
  .cred-row:last-child {{ border-bottom:none; }}
  .cred-label {{ color:#64748b; font-family:monospace; }}
  .cred-value {{ color:#e2e8f0; font-family:monospace; font-weight:600; }}
  .btn {{ display:inline-block; background:#6366f1; color:#fff; padding:11px 24px; border-radius:6px;
          text-decoration:none; font-size:13px; font-weight:600; margin-top:8px; }}
  .footer {{ padding:16px 32px; background:#13151f; border-top:1px solid #2a2d3e; font-size:11px; color:#475569; }}
  .warn {{ background:rgba(234,179,8,0.08); border:1px solid rgba(234,179,8,0.3); border-radius:6px;
           padding:12px 16px; font-size:12px; color:#ca8a04; margin-top:16px; }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div class="logo">Fin<span>Recon</span> &nbsp;<span style="font-weight:400;font-size:12px;color:#475569">Financial Reconciliation Suite</span></div>
    </div>
    <div class="body">{content}</div>
    <div class="footer">This is an automated message from FinRecon. Do not reply to this email.</div>
  </div>
</body>
</html>"""


def send_welcome_email(to_email: str, name: str, company: str, password: str) -> bool:
    """Sent when someone self-registers a new company workspace."""
    content = f"""
<h2>Welcome to FinRecon, {name}!</h2>
<p>Your workspace has been created successfully. Here are your login details:</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Password</span><span class="cred-value">{password}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Role</span><span class="cred-value">Company Admin</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Go to Dashboard →</a>
<div class="warn">⚠ Please save your password — it cannot be recovered. You can change it from the dashboard after logging in.</div>
"""
    return _send(to_email, "Welcome to FinRecon — Your Workspace is Ready", _base_template(content))


def send_account_created_email(to_email: str, name: str, company: str,
                                role: str, password: str, created_by: str) -> bool:
    """Sent when a company admin / sub-admin creates an account for someone."""
    role_label = {"ca": "CA (Run Reconciliations)", "sub_admin": "Sub-Admin",
                  "viewer": "Viewer (Read Only)"}.get(role, role.title())
    content = f"""
<h2>Your FinRecon Account is Ready</h2>
<p>Hi {name},</p>
<p><strong>{created_by}</strong> has created a FinRecon account for you under <strong>{company}</strong>.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Password</span><span class="cred-value">{password}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Role</span><span class="cred-value">{role_label}</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Log In Now →</a>
<div class="warn">⚠ Please change your password after your first login. Go to Admin tab → Change Password.</div>
"""
    return _send(to_email, f"FinRecon Account Created — {company}", _base_template(content))


def send_contact_notification(name: str, email: str, company: str,
                               msg_type: str, message: str) -> bool:
    """Notify developer when a contact/feedback message is submitted."""
    content = f"""
<h2>New {msg_type.upper()} message</h2>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">From</span><span class="cred-value">{name}</span></div>
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{email}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company or '—'}</span></div>
  <div class="cred-row"><span class="cred-label">Type</span><span class="cred-value">{msg_type}</span></div>
</div>
<p style="margin-top:16px"><strong style="color:#e2e8f0">Message:</strong></p>
<p style="background:#0f1117;padding:14px;border-radius:6px;border:1px solid #2a2d3e">{message}</p>
"""
    # Send to developer email
    cfg = _load_config()
    dev_email = cfg.get("developer_email", cfg.get("sender_email", ""))
    if not dev_email:
        return False
    return _send(dev_email, f"[FinRecon Feedback] {msg_type.title()} from {name}", _base_template(content))


def send_forgot_password_email(to_email: str, name: str, temp_password: str) -> bool:
    """Send a new temporary password directly to the user's email."""
    content = f"""
<h2>Your New Temporary Password</h2>
<p>Hi {name},</p>
<p>You requested a password reset for your FinRecon account. Here is your temporary password — use it to log in, then change it immediately from the dashboard.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Temp Password</span><span class="cred-value" style="font-size:18px;letter-spacing:0.08em">{temp_password}</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Log In Now →</a>
<div class="warn">⚠ Change your password after logging in — go to Admin tab → Change Password.<br>If you didn't request this, contact your admin immediately.</div>
"""
    return _send(to_email, "FinRecon — Your New Temporary Password", _base_template(content))


def send_temp_password_email(to_email: str, name: str, company: str,
                              temp_password: str, reset_by: str) -> bool:
    """Sent when admin resets a user's password."""
    content = f"""
<h2>Your Password Has Been Reset</h2>
<p>Hi {name},</p>
<p><strong>{reset_by}</strong> has reset your FinRecon password for <strong>{company}</strong>.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Temp Password</span><span class="cred-value">{temp_password}</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Log In & Change Password →</a>
<div class="warn">⚠ Please change your password immediately after logging in.</div>
"""
    return _send(to_email, "FinRecon — Your Password Has Been Reset", _base_template(content))


def send_registration_alert(name: str, email: str, company: str,
                             registered_at: str) -> bool:
    """
    Alert super admin immediately when a new registration comes in.
    Sent to developer_email in email_config.json.
    """
    content = f"""
<h2>New Registration — Approval Required</h2>
<p>A new account is waiting for your approval:</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Name</span><span class="cred-value">{name}</span></div>
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{email}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Registered</span><span class="cred-value">{registered_at}</span></div>
</div>
<a href="http://127.0.0.1:8000/dashboard" class="btn">Go to Dashboard to Approve →</a>
<div class="warn">⚠ This account cannot log in until you approve it from the Admin panel.</div>
"""
    cfg = _load_config()
    dev = cfg.get("developer_email", cfg.get("sender_email", ""))
    if not dev:
        return False
    return _send(dev, f"[FinRecon] New Registration Pending Approval — {name} ({company})",
                 _base_template(content))


def send_approval_email(to_email: str, name: str, company: str) -> bool:
    """Sent to the user when super admin approves their registration."""
    content = f"""
<h2>Your Account Has Been Approved</h2>
<p>Hi {name},</p>
<p>Your FinRecon account for <strong>{company}</strong> has been approved. You can now log in.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Role</span><span class="cred-value">Company Admin</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Log In Now →</a>
"""
    return _send(to_email, "FinRecon — Your Account Has Been Approved", _base_template(content))


def send_rejection_email(to_email: str, name: str, company: str,
                          reason: str = "") -> bool:
    """Sent to the user when super admin rejects their registration."""
    reason_block = (f"<p><strong>Reason:</strong> {reason}</p>" if reason else
                    "<p>No reason was provided. Please contact support if you believe this is an error.</p>")
    content = f"""
<h2>Registration Not Approved</h2>
<p>Hi {name},</p>
<p>Unfortunately your FinRecon registration for <strong>{company}</strong> was not approved.</p>
{reason_block}
<p style="margin-top:16px;font-size:12px;color:#64748b">
  If you have questions, reply to this email or contact your administrator.
</p>
"""
    return _send(to_email, "FinRecon — Registration Not Approved", _base_template(content))


def send_error_alert(module: str, error_type: str, error_msg: str,
                     traceback_str: str, user_email: str = "",
                     user_name: str = "", company: str = "",
                     occurred_at: str = "") -> bool:
    """
    Alert super admin when any reconciliation module crashes.
    Fires automatically — user sees an error, you get this email first.
    """
    cfg = _load_config()
    dev = cfg.get("developer_email", cfg.get("sender_email", ""))
    if not dev:
        return False

    # Truncate traceback for email readability
    tb_display = traceback_str[-3000:] if len(traceback_str) > 3000 else traceback_str
    tb_display = tb_display.replace('<', '&lt;').replace('>', '&gt;')

    user_info = f"{user_name} &lt;{user_email}&gt;" if user_email else "Unknown / not logged in"
    content = f"""
<h2 style="color:#ef4444">⚠ Reconciliation Error — {module}</h2>
<p>An error occurred in <strong>{module}</strong> module. The user has been shown an error message.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Module</span><span class="cred-value">{module}</span></div>
  <div class="cred-row"><span class="cred-label">Error</span><span class="cred-value" style="color:#ef4444">{error_type}</span></div>
  <div class="cred-row"><span class="cred-label">User</span><span class="cred-value">{user_info}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company or '—'}</span></div>
  <div class="cred-row"><span class="cred-label">Time</span><span class="cred-value">{occurred_at}</span></div>
</div>
<p style="margin-top:16px"><strong style="color:#e2e8f0">Error Message:</strong></p>
<p style="background:#0f1117;padding:12px;border-radius:6px;border:1px solid #ef444433;color:#fca5a5;font-family:monospace;font-size:12px">{error_msg}</p>
<p style="margin-top:16px"><strong style="color:#e2e8f0">Traceback:</strong></p>
<pre style="background:#0f1117;padding:12px;border-radius:6px;border:1px solid #2a2d3e;color:#94a3b8;font-size:11px;overflow:auto;white-space:pre-wrap">{tb_display}</pre>
"""
    return _send(dev,
                 f"[FinRecon ERROR] {module} — {error_type}",
                 _base_template(content))


def send_registration_alert(name: str, email: str, company: str,
                              registered_at: str) -> bool:
    """
    Sent to super admin (developer_email) the moment someone self-registers.
    Contains Approve / Reject links and all registration details.
    """
    cfg = _load_config()
    dev_email = cfg.get("developer_email", cfg.get("sender_email", ""))
    if not dev_email:
        return False
    content = f"""
<h2>⏳ New Registration — Approval Required</h2>
<p>A new account has been created and is waiting for your approval.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Name</span><span class="cred-value">{name}</span></div>
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{email}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Registered At</span><span class="cred-value">{registered_at}</span></div>
  <div class="cred-row"><span class="cred-label">Role Requested</span><span class="cred-value">Company Admin</span></div>
</div>
<p>Log in to FinRecon as super admin to approve or reject this registration.</p>
<a href="http://127.0.0.1:8000/dashboard" class="btn">Review in Dashboard →</a>
<div class="warn">⚠ This user cannot log in until you approve their account.</div>
"""
    return _send(dev_email,
                 f"[FinRecon] New Registration Pending Approval — {name} ({company})",
                 _base_template(content))


def send_approval_email(to_email: str, name: str, company: str) -> bool:
    """Sent to user when super admin approves their account."""
    content = f"""
<h2>✅ Your Account Has Been Approved</h2>
<p>Hi {name},</p>
<p>Your FinRecon account for <strong>{company}</strong> has been approved. You can now log in.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Email</span><span class="cred-value">{to_email}</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company}</span></div>
  <div class="cred-row"><span class="cred-label">Role</span><span class="cred-value">Company Admin</span></div>
</div>
<a href="http://127.0.0.1:8000/login" class="btn">Log In Now →</a>
"""
    return _send(to_email, "FinRecon — Your Account is Approved", _base_template(content))


def send_rejection_email(to_email: str, name: str, reason: str = "") -> bool:
    """Sent to user when super admin rejects their registration."""
    reason_block = f'<p><strong>Reason:</strong> {reason}</p>' if reason else ""
    content = f"""
<h2>Account Registration Not Approved</h2>
<p>Hi {name},</p>
<p>Unfortunately your FinRecon registration could not be approved at this time.</p>
{reason_block}
<p>If you believe this is an error, please contact us by replying to this email.</p>
"""
    return _send(to_email, "FinRecon — Registration Update", _base_template(content))


def send_error_alert(module: str, user_email: str, user_name: str,
                      company: str, error_type: str, error_msg: str,
                      traceback_str: str, occurred_at: str) -> bool:
    """
    Sent to super admin (developer_email) when any reconciliation module crashes.
    Fires before the user even sees the error so you can investigate proactively.
    """
    cfg = _load_config()
    dev_email = cfg.get("developer_email", cfg.get("sender_email", ""))
    if not dev_email:
        return False

    # Truncate traceback to keep email readable
    tb_display = traceback_str[-3000:] if len(traceback_str) > 3000 else traceback_str
    tb_html = tb_display.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('\n', '<br>')

    content = f"""
<h2>🚨 Reconciliation Error — {module}</h2>
<p>An error occurred in <strong>{module}</strong>. The user has been shown an error message.
Investigate before they follow up.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Module</span><span class="cred-value">{module}</span></div>
  <div class="cred-row"><span class="cred-label">User</span><span class="cred-value">{user_name} ({user_email})</span></div>
  <div class="cred-row"><span class="cred-label">Company</span><span class="cred-value">{company or '—'}</span></div>
  <div class="cred-row"><span class="cred-label">Error</span><span class="cred-value" style="color:#f87171">{error_type}: {error_msg[:200]}</span></div>
  <div class="cred-row"><span class="cred-label">Time</span><span class="cred-value">{occurred_at}</span></div>
</div>
<p style="margin-top:18px"><strong style="color:#e2e8f0">Traceback:</strong></p>
<pre style="background:#0f1117;border:1px solid #2a2d3e;border-radius:6px;padding:14px;
     font-size:11px;color:#94a3b8;overflow-x:auto;white-space:pre-wrap">{tb_html}</pre>
"""
    return _send(dev_email,
                 f"[FinRecon ERROR] {module} — {error_type} — {user_email}",
                 _base_template(content))
