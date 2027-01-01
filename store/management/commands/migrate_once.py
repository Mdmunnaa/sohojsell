"""কন্টেইনার চালুর সময় migrate — একাধিক কন্টেইনার একসাথে চালু হলেও একবারে একটাই চালায়।

deploy/container-start.sh থেকে ডাকা হয়। সাইট কয়েকটা কন্টেইনারে চললে (APP_INSTANCES) নতুন deploy-এর পর
কয়েকটা একসাথে চালু হতে পারে। দুটো একসাথে একই migration চালালে ডেটার migration দুবার বসে যেতে পারে, তাই
ডাটাবেসে একটা তালা (Postgres advisory lock) নিয়ে তারপর migrate; বাকিরা অপেক্ষা করে, তালা পেলে দেখে আর কিছু বাকি নেই।

তালাটা আলাদা একটা সংযোগে, খোলা transaction-এর ভেতরে (pg_advisory_xact_lock) — Neon-এর pooler (transaction
mode) সংযোগ বদলে দিলেও transaction চলাকালীন সংযোগটা একই থাকে, তাই তালা ঠিক থাকে। Postgres ছাড়া (লোকাল
SQLite) সরাসরি migrate।
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import DEFAULT_DB_ALIAS, connections

# যেকোনো নির্দিষ্ট সংখ্যা — শুধু এই কাজের তালা চেনার জন্য
LOCK_KEY = 7340501
# অন্য কন্টেইনার এর চেয়ে বেশি সময় migrate করলে অপেক্ষা ছেড়ে সাইট চালু (বড় migration আগের কন্টেইনারই শেষ করবে)
WAIT_SECONDS = 240


class Command(BaseCommand):
    help = 'migrate, কিন্তু একাধিক কন্টেইনার একসাথে চালু হলে একবারে একটাই'

    def handle(self, *args, **options):
        if connections[DEFAULT_DB_ALIAS].vendor != 'postgresql':
            call_command('migrate', interactive=False)
            return
        lock = connections.create_connection(DEFAULT_DB_ALIAS)
        try:
            with lock.cursor() as cursor:
                cursor.execute('BEGIN')
                cursor.execute(f"SET LOCAL lock_timeout = '{WAIT_SECONDS}s'")
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_KEY])
            call_command('migrate', interactive=False)
        finally:
            try:
                with lock.cursor() as cursor:
                    cursor.execute('ROLLBACK')   # তালা ছাড়ে; এই সংযোগে লেখার কিছু ছিল না
            finally:
                lock.close()
