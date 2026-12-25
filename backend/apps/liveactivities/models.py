"""ActivityKit push tokens (see CLAUDE.md "iOS Live Activity & widget").

One row per running Live Activity on one device. A token is a bearer
capability for that activity (anyone holding it plus our APNs key can draw
on that student's Lock Screen), so it is stored encrypted, never in the
clear, and looked up by a keyed digest:

- ``token_digest`` = HMAC-SHA256(token) — unique, used for upsert/dedup
  without decrypting every row;
- ``token_ciphertext`` = Fernet(token) — the only way back to the raw
  token, needed because APNs wants it in the request path.

Rows only live as long as the order is active: the sender deletes them
once it has sent the "end" event (delivered / refused / cancelled /
expired), APNs 410/BadDeviceToken removes dead ones, and anything older
than LIVE_ACTIVITY_TOKEN_MAX_AGE_HOURS is purged opportunistically (an
activity can't outlive 8 h + 4 h on the Lock Screen anyway).
"""

from django.db import models


class LiveActivityToken(models.Model):
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="live_activity_tokens")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="live_activity_tokens")
    token_digest = models.CharField(max_length=64, unique=True)
    token_ciphertext = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["order", "student"])]

    def __str__(self):
        return f"Live Activity token for order {self.order_id} (student {self.student_id})"
