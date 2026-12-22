from django.apps import AppConfig


class StoreConfig(AppConfig):
    name = 'store'

    def ready(self):
        from . import health  # noqa: F401 — system check রেজিস্টার করা
        from django.db.models.signals import post_delete
        from . import domains
        from .models import Shop
        post_delete.connect(domains.forget_on_delete, sender=Shop, dispatch_uid='shop_domain_forget')
