"""
বাকির তাগাদা নিজে থেকে পাঠানো (দিনে একবার চালান — Render Cron Job বা Cloudflare Cron):
    python manage.py due_reminders
যেসব দোকানে "নিজে থেকে তাগাদা" চালু আছে, সেখানে বাকি থাকা কাস্টমারদের নির্ধারিত দিন পর পর SMS যায়।
সাথে মেয়াদ শেষ হওয়া দোকানগুলো ফ্রি প্যাকেজে নামানো হয়।
"""
from django.core.management.base import BaseCommand

from store import dues, plans


class Command(BaseCommand):
    help = 'বাকি থাকা কাস্টমারদের নিজে থেকে তাগাদা SMS (যেসব দোকানে চালু)'

    def handle(self, *args, **options):
        sent = dues.run_auto_reminders()
        total = sum(sent.values())
        self.stdout.write(f'{len(sent)} shop(s), {total} reminder SMS sent')
        moved = plans.downgrade_expired()          # ট্রায়াল/পেইড মেয়াদ শেষ → ফ্রি প্যাকেজ, মালিককে SMS (store/plans.py)
        self.stdout.write(f'{moved} shop(s) moved to the Free plan')
