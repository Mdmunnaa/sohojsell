"""
Amazon SES দিয়ে ইমেইল পাঠানো (মুন্না, ৩১ ডিসেম্বর ২০২৬: "AWS-এর মেইল সিস্টেম করে দাও")।

কেন SMTP না: Cloudflare Container থেকে বাইরে SMTP পোর্ট খোলা থাকবে এমন নিশ্চয়তা নেই, HTTPS (৪৪৩) সবসময় খোলা —
তাই SES-এর HTTPS API (sesv2 SendEmail, Raw)। boto3 আগে থেকেই আছে (R2-এর জন্য django-storages[s3])।

চাবি Cloudflare-এর Worker → Settings → Variables and Secrets-এ, "Secret" হিসেবে (কোডে বা wrangler.jsonc-এ না):
  AWS_SES_ACCESS_KEY_ID, AWS_SES_SECRET_ACCESS_KEY — IAM ইউজারের, শুধু ses:SendEmail / ses:SendRawEmail অনুমতি
  AWS_SES_REGION — ap-southeast-1 (Singapore; sellpunch.com এখানে যাচাই করা) — wrangler.jsonc-এ
চাবি না থাকলে settings.py এই ব্যাকএন্ড বাছে না (লোকাল/টেস্টে ইমেইল শুধু লগে বা মেমরিতে)।
"""
import logging
from email.policy import SMTP

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)


class SESEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self._client = None

    def _get_client(self):
        if self._client is None:
            import boto3
            from botocore.config import Config
            self._client = boto3.client(
                'sesv2', region_name=settings.AWS_SES_REGION,
                aws_access_key_id=settings.AWS_SES_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SES_SECRET_ACCESS_KEY,
                config=Config(connect_timeout=5, read_timeout=15, retries={'max_attempts': 2}))
        return self._client

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages or []:
            recipients = message.recipients()
            if not recipients:
                continue
            try:
                self._get_client().send_email(
                    FromEmailAddress=message.from_email or settings.DEFAULT_FROM_EMAIL,
                    Destination={'ToAddresses': list(message.to), 'CcAddresses': list(message.cc),
                                 'BccAddresses': list(message.bcc)},
                    Content={'Raw': {'Data': message.message().as_bytes(policy=SMTP)}})
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
                logger.exception('SES send failed to %s', recipients)
        return sent
