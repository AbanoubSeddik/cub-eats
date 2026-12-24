"""Credential checks used both when minting tickets and by connected
consumers to re-validate their principal (sync — wrap in
database_sync_to_async from consumers)."""

from django.utils import timezone

from apps.restaurants.models import Driver, Restaurant
from apps.restaurants.tokens import credential_fingerprint, fingerprints_match
from apps.students.models import StudentSession


def restaurant_credential(restaurant):
    return credential_fingerprint(restaurant.dashboard_token_hash)


def driver_credential(driver):
    return credential_fingerprint(driver.token_hash)


def restaurant_still_valid(restaurant_id, credential):
    current = Restaurant.objects.filter(pk=restaurant_id).values_list("dashboard_token_hash", flat=True).first()
    return current is not None and fingerprints_match(credential_fingerprint(current), credential)


def driver_still_valid(driver_id, credential):
    current = Driver.objects.filter(pk=driver_id, is_active=True).values_list("token_hash", flat=True).first()
    return current is not None and fingerprints_match(credential_fingerprint(current), credential)


def student_session_still_valid(session_id, student_id):
    """The session the ticket was minted from still exists for this student
    (logout / session revocation deletes it). If the session model carries
    an expiry (`expires_at`), an expired session is invalid too."""
    session = StudentSession.objects.filter(pk=session_id, student_id=student_id).first()
    if session is None:
        return False
    expires_at = getattr(session, "expires_at", None)
    return expires_at is None or expires_at > timezone.now()
