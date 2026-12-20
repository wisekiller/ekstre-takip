from app.core.account_settings import integration_settings, pdf_page_limit
from app.core.account_scope import account_uploads_dir
import os
import json
import hashlib
import imaplib
import email
from email.header import decode_header
from pathlib import Path
import sys
import time
import re
import subprocess
import uuid
import logging
from app.jobs.queue import JobCancelledError
from app.integrations.pdf import _terminate, is_pdf_content

from sqlmodel import select
from app.persistence.database import Session

from app.persistence.database import engine
from app.persistence.models import AppSetting, ProcessedMail, Statement
from app.persistence.files import delete_uploaded_file, missing_sources, staging_path, relative_source
from app.core.config import SETTINGS
from app.statements.validation import safe_json_list

IMAP_SERVER = SETTINGS.imap_server
IMAP_PORT = SETTINGS.imap_port


def decode_mime_words(header_val):
    if not header_val:
        return ""

    decoded = decode_header(header_val)
    header_text = ""

    for content, encoding in decoded:
        if isinstance(content, bytes):
            header_text += content.decode(
                encoding or "utf-8",
                errors="ignore"
            )
        else:
            header_text += content

    return header_text


def html_to_pdf(html_content, output_path, cancel_event=None, *, plain_text=False):
    if cancel_event and cancel_event.is_set():
        raise JobCancelledError()
    args = [sys.executable, "-I", "-B", str(Path(__file__).with_name("render.py"))]
    if plain_text:
        args.append("--plain")
    payload = html_content[:2_000_000].encode("utf-8")
    with open(output_path, "xb") as output:
        process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL,
                                   start_new_session=os.name != "nt",
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    deadline = time.monotonic() + 60
    first = True
    try:
        while True:
            if cancel_event and cancel_event.is_set():
                raise JobCancelledError()
            if time.monotonic() > deadline:
                raise RuntimeError("HTML dönüştürme 60 saniye sınırını aştı.")
            try:
                process.communicate(input=payload if first else None, timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                first = False
        if process.returncode == 2:
            raise MailScanError("WeasyPrint başlatılamadı. Kurulum denetimini çalıştırın.")
        if process.returncode:
            raise MailScanError("E-posta içeriği PDF’ye dönüştürülemedi.")
    finally:
        _terminate(process)


def reopen_deleted_sources(session, sources):
    identities = {uid for uid, _ in sources if uid}
    hashes = {digest for _, digest in sources if digest}
    manual = any(not uid and digest for uid, digest in sources)
    reopened = 0
    for completed_mail in session.exec(select(ProcessedMail)).all():
        recorded_hashes = set(safe_json_list(completed_mail.file_hashes))
        legacy_manual_match = (
            manual and completed_mail.file_hashes is None
        )
        if (
            completed_mail.mail_identity in identities
            or hashes.intersection(recorded_hashes)
            or legacy_manual_match
        ):
            session.delete(completed_mail)
            reopened += 1
    return reopened

def mark_mail_completed(mail_identity, file_hashes=None):
    encoded_hashes = json.dumps(sorted(set(file_hashes or ())))
    with Session(engine) as session:
        record = session.get(ProcessedMail, mail_identity)
        if record is None:
            record = ProcessedMail(mail_identity=mail_identity, file_hashes=encoded_hashes)
        else:
            try:
                previous = set(json.loads(record.file_hashes or "[]"))
            except (json.JSONDecodeError, TypeError):
                previous = set()
            record.file_hashes = json.dumps(sorted(previous.union(file_hashes or ())))
        session.add(record)
        session.commit()


def get_payload_hash(payload):
    return hashlib.md5(payload).hexdigest()


def _scan_index(directory, automatic):
    with Session(engine) as db:
        rows = db.exec(select(Statement.mail_uid, Statement.file_hash, Statement.source, Statement.bank_name)).all()
        completed = db.exec(select(ProcessedMail.mail_identity, ProcessedMail.file_hashes)).all()
        failed = dict(db.exec(select(AppSetting.key, AppSetting.value).where(
            AppSetting.key.startswith("mail-failure:")
        )).all())
    missing = missing_sources(directory, (row.source for row in rows))
    hashes = {row.file_hash for row in rows if row.file_hash and row.source not in missing
              and (automatic or not row.bank_name.startswith("HATA -"))}
    absent = {row.mail_uid for row in rows if row.source in missing
              or (not automatic and row.bank_name.startswith("HATA -"))}
    done = {uid for uid, digests in completed if uid not in absent and set(safe_json_list(digests)) <= hashes}
    return hashes, done, failed


def _record_failure(key, fingerprint):
    with Session(engine) as db:
        if fingerprint:
            db.merge(AppSetting(key=key, value=fingerprint))
        elif record := db.get(AppSetting, key):
            db.delete(record)
        db.commit()


MAX_MAIL_SIZE = SETTINGS.max_mail_bytes
MAX_ATTACHMENT_SIZE = SETTINGS.max_attachment_bytes


class MailScanError(RuntimeError):
    pass


class PermanentMailError(MailScanError):
    retryable = False


class MailItemError(str):
    def __new__(cls, message, retryable=False):
        value = super().__new__(cls, message)
        value.retryable = retryable
        return value


def _list_messages(mail, email_user, email_pass, folder_name, report):
    report('authenticating', 'Mail hesabında oturum açılıyor...')
    try:
        mail.login(email_user, email_pass)
    except imaplib.IMAP4.error as exc:
        if "AUTHENTICATIONFAILED" in str(exc).upper():
            raise PermanentMailError("Mail giriş bilgileri doğrulanamadı.") from exc
        raise
    report('listing', 'Ekstre klasörü ve e-posta listesi hazırlanıyor...')
    status, _ = mail.select(f'"{folder_name}"', readonly=True)
    if status != 'OK':
        raise PermanentMailError("Mail klasörü açılamadı.")
    _, validity_values = mail.response("UIDVALIDITY")
    validity = validity_values[0] if validity_values else None
    if not validity or not validity.isdigit():
        raise MailScanError("Mail sunucusu geçerli UIDVALIDITY bilgisi döndürmedi.")
    uid_validity = validity.decode("ascii")
    status, messages = mail.uid('search', None, 'ALL')
    if status != 'OK':
        raise MailScanError("Mail listesi alınamadı.")
    return uid_validity, messages


def _fetch_message(mail, mail_id, check_cancel):
    status, metadata = mail.uid('fetch', mail_id, '(RFC822.SIZE)')
    size_data = b' '.join(part for part in (metadata or []) if isinstance(part, bytes))
    size = re.search(rb'RFC822.SIZE\s+(\d+)', size_data, re.I)
    if status != 'OK' or not size:
        raise MailScanError("Mail boyutu doğrulanamadı.")
    if int(size.group(1)) > MAX_MAIL_SIZE:
        raise PermanentMailError(f"Mail {SETTINGS.max_mail_mb} MB sınırını aşıyor; indirilmedi.")
    check_cancel()
    status, data = mail.uid('fetch', mail_id, '(BODY.PEEK[])')
    if status != 'OK':
        raise MailScanError("Mail içeriği alınamadı.")
    bodies = [part[1] for part in data if isinstance(part, tuple)]
    if not bodies or sum(len(body) for body in bodies) > MAX_MAIL_SIZE:
        raise PermanentMailError("Mail boyutu/içeriği geçersiz.")
    return email.message_from_bytes(bodies[0])


def _message_parts(msg, check_cancel):
    attachments, html_body, plain_body = [], None, None
    for part in msg.walk():
        check_cancel()
        name = decode_mime_words(part.get_filename()) if part.get_filename() else ''
        if name.lower().endswith('.pdf'):
            attachments.append((part, os.path.basename(name)))
        elif not name and part.get_content_type() == 'text/html':
            body = part.get_payload(decode=True) or b''
            html_body = body.decode(part.get_content_charset() or 'utf-8', errors='replace')
        elif not name and part.get_content_type() == 'text/plain':
            body = part.get_payload(decode=True) or b''
            plain_body = body.decode(part.get_content_charset() or 'utf-8', errors='replace')
    return attachments, html_body, plain_body


def fetch_and_process_emails(process_pdf_callback, uploads_dir, cancel_event=None, progress_callback=None, *, automatic=False):
    settings = integration_settings()
    email_user, email_pass = settings["email_user"].strip(), settings["email_password"].replace(" ", "").strip()
    folder_name = settings["mail_folder"]
    if not email_user or not email_pass:
        raise PermanentMailError("Gmail adresi veya uygulama parolası tanımlı değil.")
    staging_dir = account_uploads_dir()
    os.makedirs(staging_dir, exist_ok=True)
    mail = None
    errors = []

    def check_cancel():
        if cancel_event and cancel_event.is_set():
            raise JobCancelledError()

    def report(stage, message, current=None, total=None):
        if progress_callback:
            try:
                progress_callback(stage, message, current=current, total=total)
            except Exception:
                logging.getLogger(__name__).exception("Mail tarama ilerlemesi kaydedilemedi.")

    def remove_staging_file(path):
        if not os.path.isfile(path):
            return
        with Session(engine) as db:
            referenced = db.exec(select(Statement.id).where(Statement.source.in_((path, relative_source(staging_dir, path))))).first()
        if referenced is None:
            delete_uploaded_file(uploads_dir, path)

    def process_file(path, identity, digest):
        try:
            check_cancel()
            return process_pdf_callback(path, identity, digest)
        finally:
            remove_staging_file(path)

    try:
        report('connecting', 'Mail sunucusuna bağlanılıyor...')
        mail = imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT, timeout=30)
        uid_validity, messages = _list_messages(mail, email_user, email_pass, folder_name, report)
        if not messages or not messages[0]:
            report('complete', 'Taranacak e-posta bulunamadı.', current=0, total=0)
            return []
        mail_ids = messages[0].split()
        total_mails = len(mail_ids)
        report('scanning', f'{total_mails} e-posta kontrol edilecek.', current=0, total=total_mails)
        hashes, completed, failed = _scan_index(uploads_dir, automatic)
        fingerprint = hashlib.sha256(str((MAX_MAIL_SIZE, MAX_ATTACHMENT_SIZE, pdf_page_limit(),
                                          SETTINGS.gemini_model, SETTINGS.ocr_language, "weasyprint")).encode()).hexdigest()
        for mail_index, mail_id in enumerate(mail_ids, start=1):
            check_cancel()
            uid = mail_id.decode('ascii')
            identity = f"{email_user}|{folder_name}|{uid_validity}|{uid}"
            report('scanning', f'E-postalar kontrol ediliyor ({mail_index}/{total_mails})...', current=mail_index, total=total_mails)
            if identity in completed:
                continue
            key = "mail-failure:" + hashlib.sha256(identity.encode()).hexdigest()
            if automatic and failed.get(key) == fingerprint:
                continue
            start = len(errors)
            try:
                msg = _fetch_message(mail, mail_id, check_cancel)
                attachments, html_body, plain_body = _message_parts(msg, check_cancel)
                handled, complete, mail_hashes = False, True, set()
                for part, name in attachments:
                    check_cancel()
                    payload = part.get_payload(decode=True) or b''
                    if not payload or len(payload) > MAX_ATTACHMENT_SIZE or not is_pdf_content(payload):
                        errors.append(MailItemError(f"UID {uid}: PDF eki boş, geçersiz veya {SETTINGS.max_attachment_mb} MB sınırını aşıyor."))
                        complete = False
                        continue
                    digest = get_payload_hash(payload)
                    mail_hashes.add(digest)
                    if digest in hashes:
                        handled = True
                        continue
                    path = staging_path(staging_dir, name)
                    try:
                        with open(path, 'xb') as output:
                            output.write(payload)
                    except OSError:
                        remove_staging_file(path)
                        raise
                    report('processing', f'PDF ekstresi işleniyor ({mail_index}/{total_mails})...', current=mail_index, total=total_mails)
                    result = process_file(path, identity, digest)
                    success = result and result.get('status') in ('added', 'duplicate')
                    handled = handled or success
                    complete = complete and success
                    if success:
                        hashes.add(digest)
                    else:
                        errors.append(MailItemError(
                            f"UID {uid}: {(result or {}).get('message') or 'PDF işlenemedi.'}",
                            retryable=bool(result and result.get('retryable')),
                        ))
                mail_body = html_body if html_body else plain_body
                if not attachments and mail_body:
                    digest = get_payload_hash(mail_body.encode('utf-8'))
                    mail_hashes.add(digest)
                    if digest in hashes:
                        handled = True
                    else:
                        path = os.path.join(staging_dir, f'html_uid_{uid}_{uuid.uuid4().hex}.pdf')
                        try:
                            report('converting', f'E-posta içeriği PDF’e dönüştürülüyor ({mail_index}/{total_mails})...', current=mail_index, total=total_mails)
                            html_to_pdf(mail_body, path, cancel_event, plain_text=not bool(html_body))
                            if os.path.getsize(path) > MAX_ATTACHMENT_SIZE:
                                raise PermanentMailError(f"Üretilen PDF {SETTINGS.max_attachment_mb} MB sınırını aşıyor.")
                            report('processing', f'Dönüştürülen ekstre işleniyor ({mail_index}/{total_mails})...', current=mail_index, total=total_mails)
                            check_cancel()
                            result = process_pdf_callback(path, identity, digest, source_type="mail_body")
                            success = result and result.get('status') in ('added', 'duplicate')
                            handled, complete = success, success
                            if success:
                                hashes.add(digest)
                            else:
                                errors.append(MailItemError(
                                    f"UID {uid}: {(result or {}).get('message') or 'HTML ekstresi işlenemedi.'}",
                                    retryable=bool(result and result.get('retryable')),
                                ))
                        finally:
                            remove_staging_file(path)
                if not attachments and not mail_body:
                    raise PermanentMailError("İşlenebilir mail içeriği bulunamadı.")
                if handled and complete:
                    mark_mail_completed(identity, mail_hashes)
                    completed.add(identity)
            except JobCancelledError:
                raise
            except Exception as exc:
                message = str(exc) if isinstance(exc, MailScanError) else "Mail işlenemedi."
                errors.append(MailItemError(f"UID {uid}: {message[:200]}", retryable=getattr(exc, "retryable", True)))
            if len(errors) > start and not any(e.retryable for e in errors[start:]):
                _record_failure(key, fingerprint)
            elif key in failed:
                _record_failure(key, None)
        report('complete', 'Mail taraması tamamlanıyor...', current=total_mails, total=total_mails)
        return errors
    except JobCancelledError:
        raise
    except MailScanError:
        raise
    except Exception as exc:
        raise MailScanError(f"Mail bağlantısı/taraması başarısız: {type(exc).__name__}") from exc
    finally:
        if mail:
            try:
                mail.logout()
            except Exception:
                pass
