"""Move the personal API tokens from DRF's plain-text table to accounts.ApiToken, which keeps only their hash.

Clients keep sending the same token. The plain text is deleted here, so this cannot be undone: after migrating back,
users create new tokens.
"""

import hashlib

from django.db import migrations


def hash_tokens(apps, schema_editor):
    """Store the hash of every token with its creation time, then delete the plain text."""
    Token = apps.get_model("authtoken", "Token")
    ApiToken = apps.get_model("accounts", "ApiToken")
    for token in Token.objects.all():
        ApiToken.objects.create(user_id=token.user_id, key_hash=hashlib.sha256(token.key.encode()).hexdigest())
        # auto_now_add ignores a given time.
        ApiToken.objects.filter(user_id=token.user_id).update(created_at=token.created)
    Token.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_api_token"),
        ("authtoken", "0004_alter_tokenproxy_options"),
    ]

    operations = [migrations.RunPython(hash_tokens, migrations.RunPython.noop)]
