from .models import Referral, Student


def apply_referral_code(referee, code):
    """Best-effort — never blocks account creation. Only ever called for a
    brand-new Student row (see VerifyOtpView: applies on first login for a
    phone number, not on every login — see CLAUDE.md for why this is the
    chosen UX flow). Returns None on success, or a short user-facing error
    string if the code couldn't be applied; the account still gets created
    either way.

    Doesn't grant any reward itself — that only happens on the referee's
    first successfully paid order (see
    apps.orders.services._maybe_grant_referral_reward), specifically to
    avoid free-signup abuse with no real order ever completing.
    """
    code = code.strip().upper()
    if not code:
        return None

    try:
        referrer = Student.objects.get(referral_code=code)
    except Student.DoesNotExist:
        return "That referral code doesn't exist."

    # Structurally near-impossible given referee is a brand-new row at this
    # point (a returning student's own code could never reach here — see
    # VerifyOtpView), but kept as an explicit guard per the "prevent
    # applying your own code to yourself" requirement rather than relying
    # solely on that structural guarantee, which could silently stop
    # holding if the calling flow ever changes.
    if referrer.phone_number == referee.phone_number:
        return "You can't refer yourself."

    Referral.objects.create(referrer=referrer, referee=referee)
    return None
