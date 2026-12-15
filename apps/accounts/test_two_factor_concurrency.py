from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import ValidationError
from django.db import (
    IntegrityError,
    close_old_connections,
    connections,
    transaction,
)
from django.utils import timezone

from .session_security import create_user_session
from .two_factor_challenges import (
    issue_two_factor_challenge,
    consume_two_factor_challenge,
)
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
    TwoFactorRecoveryCode,
)
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_recovery import (
    generate_recovery_codes,
    consume_recovery_code,
    revoke_recovery_codes,
)
from .two_factor_reauthentication import (
    STEP_UP_PROOF_KEY,
    initiate_step_up,
    complete_step_up,
    consume_step_up_proof,
)
from .two_factor_session import mark_two_factor_verified


pytestmark = pytest.mark.django_db(transaction=True)

User = get_user_model()
Purpose = TwoFactorChallenge.Purpose

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"
WRONG_OTP = "654321"
SESSION_KEY = "shield-concurrency-session"
ACTION = "change_username"


@pytest.fixture
def user():
    account = User.objects.create_user(
        username="ConcurrencyShield",
        email="concurrency@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )

    TwoFactorSettings.objects.create(
        user=account,
        enabled=True,
        enabled_at=timezone.now(),
    )

    return account


def run_parallel(operation, workers=2):
    barrier = Barrier(workers)

    def execute(index):
        close_old_connections()

        try:
            barrier.wait(timeout=15)

            return operation(index)

        finally:
            connections.close_all()

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:
        futures = [
            executor.submit(execute, index)
            for index in range(workers)
        ]

        return [
            future.result(timeout=30)
            for future in futures
        ]


def issue(user, purpose=Purpose.LOGIN):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        challenge, code = issue_two_factor_challenge(
            user=user,
            purpose=purpose,
            session_key=SESSION_KEY,
        )

    return challenge


def consume(user, challenge, code=OTP):
    return consume_two_factor_challenge(
        user=user,
        challenge_id=challenge.pk,
        purpose=challenge.purpose,
        session_key=SESSION_KEY,
        code=code,
    )


def create_request(rf, user):
    request = rf.get("/")

    request.user = user
    request.session = SessionStore()
    request.session.create()

    create_user_session(
        user=user,
        session_key=request.session.session_key,
        request=request,
    )

    assert mark_two_factor_verified(request)

    request.session.save()

    return request


def create_action_proof(request):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        initiate_step_up(
            request=request,
            action=ACTION,
        )

    assert complete_step_up(
        request=request,
        code=OTP,
    )

    request.session.save()

    return TwoFactorActionProof.objects.get(
        pk=request.session[STEP_UP_PROOF_KEY][
            "proof_id"
        ]
    )


# TEST-937
@pytest.mark.parametrize("workers", [2, 4, 8])
def test_concurrent_otp_consumption_has_one_winner(
    user,
    workers,
):
    challenge = issue(user)

    results = run_parallel(
        lambda index: consume(user, challenge),
        workers=workers,
    )

    assert results.count(True) == 1
    assert results.count(False) == workers - 1

    challenge.refresh_from_db()

    assert challenge.used_at is not None
    assert challenge.revoked_at is None


# TEST-938
@pytest.mark.parametrize("workers", [2, 4, 8])
def test_concurrent_recovery_code_has_one_winner(
    user,
    workers,
):
    codes = generate_recovery_codes(user=user)

    results = run_parallel(
        lambda index: consume_recovery_code(
            user=user,
            code=codes[0],
        ),
        workers=workers,
    )

    assert results.count(True) == 1
    assert results.count(False) == workers - 1

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=False,
    ).count() == 1


# TEST-939
def test_distinct_recovery_codes_can_be_consumed(
    user,
):
    codes = generate_recovery_codes(user=user)

    results = run_parallel(
        lambda index: consume_recovery_code(
            user=user,
            code=codes[index],
        ),
        workers=4,
    )

    assert results == [True] * 4

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=False,
    ).count() == 4


# TEST-940
@pytest.mark.parametrize("workers", [2, 5, 8])
def test_concurrent_wrong_otp_attempts_are_bounded(
    user,
    workers,
):
    challenge = issue(user)

    results = run_parallel(
        lambda index: consume(
            user,
            challenge,
            WRONG_OTP,
        ),
        workers=workers,
    )

    assert results == [False] * workers

    challenge.refresh_from_db()

    assert challenge.failed_attempts == min(
        workers,
        5,
    )

    assert challenge.used_at is None

    if workers >= 5:
        assert challenge.revoked_at is not None
    else:
        assert challenge.revoked_at is None


# TEST-941
def test_correct_and_wrong_otp_race(user):
    challenge = issue(user)

    def operation(index):
        code = OTP if index == 0 else WRONG_OTP

        return consume(
            user,
            challenge,
            code,
        )

    results = run_parallel(operation)

    assert results == [True, False]

    challenge.refresh_from_db()

    assert challenge.used_at is not None
    assert challenge.failed_attempts in {0, 1}


# TEST-942
@pytest.mark.parametrize("workers", [2, 4, 8])
def test_concurrent_challenge_creation_respects_cooldown(
    user,
    workers,
):
    def operation(index):
        try:
            issue_two_factor_challenge(
                user=user,
                purpose=Purpose.LOGIN,
                session_key=f"session-{index}",
            )

        except ValidationError as error:
            return error.code

        return "created"

    results = run_parallel(
        operation,
        workers=workers,
    )

    assert results.count("created") == 1

    assert results.count(
        "challenge_cooldown"
    ) == workers - 1

    assert TwoFactorChallenge.objects.filter(
        user=user
    ).count() == 1


# TEST-943
def test_concurrent_different_purposes_share_cooldown(
    user,
):
    purposes = [
        Purpose.LOGIN,
        Purpose.REAUTH,
        Purpose.ENABLE,
        Purpose.DISABLE,
    ]

    def operation(index):
        try:
            issue_two_factor_challenge(
                user=user,
                purpose=purposes[index],
                session_key=f"session-{index}",
            )

        except ValidationError as error:
            return error.code

        return "created"

    results = run_parallel(
        operation,
        workers=4,
    )

    assert results.count("created") == 1
    assert results.count("challenge_cooldown") == 3


# TEST-944
def test_concurrent_recovery_regeneration(
    user,
):
    results = run_parallel(
        lambda index: generate_recovery_codes(
            user=user
        )
    )

    assert all(
        len(codes) == 10
        for codes in results
    )

    assert TwoFactorRecoveryCode.objects.filter(
        user=user
    ).count() == 20

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count() == 10

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        revoked_at__isnull=False,
    ).count() == 10


# TEST-945
def test_recovery_consumption_and_revocation_race(
    user,
):
    codes = generate_recovery_codes(user=user)

    def operation(index):
        if index == 0:
            return consume_recovery_code(
                user=user,
                code=codes[0],
            )

        return revoke_recovery_codes(
            user=user
        )

    consumed, revoked = run_parallel(operation)

    assert int(consumed) + revoked == 10

    assert not TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).exists()

    assert not TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=False,
        revoked_at__isnull=False,
    ).exists()


# TEST-946
@pytest.mark.parametrize("workers", [2, 4, 8])
def test_concurrent_action_proof_has_one_winner(
    rf,
    user,
    workers,
):
    request = create_request(rf, user)

    proof = create_action_proof(request)

    session_key = request.session.session_key

    def operation(index):
        concurrent_request = rf.get("/")

        concurrent_request.user = User.objects.get(
            pk=user.pk
        )

        concurrent_request.session = SessionStore(
            session_key=session_key
        )

        return consume_step_up_proof(
            request=concurrent_request,
            action=ACTION,
        )

    results = run_parallel(
        operation,
        workers=workers,
    )

    assert results.count(True) == 1
    assert results.count(False) == workers - 1

    proof.refresh_from_db()

    assert proof.consumed_at is not None


# TEST-947
def test_concurrent_step_up_completion_creates_one_proof(
    rf,
    user,
):
    request = create_request(rf, user)

    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        challenge = initiate_step_up(
            request=request,
            action=ACTION,
        )

    request.session.save()

    session_key = request.session.session_key

    def operation(index):
        concurrent_request = rf.get("/")

        concurrent_request.user = User.objects.get(
            pk=user.pk
        )

        concurrent_request.session = SessionStore(
            session_key=session_key
        )

        return complete_step_up(
            request=concurrent_request,
            code=OTP,
        )

    results = run_parallel(
        operation,
        workers=4,
    )

    assert results.count(True) == 1
    assert results.count(False) == 3

    assert TwoFactorActionProof.objects.filter(
        challenge=challenge
    ).count() == 1


# TEST-948
def test_action_proof_cannot_cross_sessions(
    rf,
    user,
):
    first_request = create_request(rf, user)

    proof = create_action_proof(first_request)

    second_request = create_request(rf, user)

    second_request.session[
        STEP_UP_PROOF_KEY
    ] = deepcopy(
        first_request.session[STEP_UP_PROOF_KEY]
    )

    assert not consume_step_up_proof(
        request=second_request,
        action=ACTION,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-949
def test_database_rejects_duplicate_pending_challenge(
    user,
):
    challenge = issue(user)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorChallenge.objects.create(
                user=user,
                purpose=challenge.purpose,
                code_hash=challenge.code_hash,
                session_binding_hash=(
                    challenge.session_binding_hash
                ),
                credential_binding_hash=(
                    challenge.credential_binding_hash
                ),
                expires_at=(
                    timezone.now()
                    + timedelta(minutes=5)
                ),
            )

    assert TwoFactorChallenge.objects.filter(
        user=user
    ).count() == 1


# TEST-950
@pytest.mark.parametrize(
    "attempts",
    [6, 10, 100],
)
def test_database_rejects_excessive_attempt_count(
    user,
    attempts,
):
    challenge = issue(user)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorChallenge.objects.filter(
                pk=challenge.pk
            ).update(
                failed_attempts=attempts
            )

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 0


# TEST-951
def test_database_rejects_used_and_revoked_challenge(
    user,
):
    challenge = issue(user)

    now = timezone.now()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorChallenge.objects.filter(
                pk=challenge.pk
            ).update(
                used_at=now,
                revoked_at=now,
            )


# TEST-952
def test_database_rejects_expired_challenge_usage(
    user,
):
    challenge = issue(user)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorChallenge.objects.filter(
                pk=challenge.pk
            ).update(
                used_at=challenge.expires_at
            )


# TEST-953
def test_database_rejects_invalid_challenge_purpose(
    user,
):
    challenge = issue(user)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorChallenge.objects.filter(
                pk=challenge.pk
            ).update(
                purpose="invalid"
            )


# TEST-954
def test_database_rejects_invalid_2fa_configuration(
    user,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorSettings.objects.filter(
                user=user
            ).update(
                enabled=True,
                enabled_at=None,
            )


# TEST-955
def test_database_rejects_used_and_revoked_recovery_code(
    user,
):
    generate_recovery_codes(user=user)

    recovery = TwoFactorRecoveryCode.objects.filter(
        user=user
    ).first()

    now = timezone.now()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorRecoveryCode.objects.filter(
                pk=recovery.pk
            ).update(
                used_at=now,
                revoked_at=now,
            )


# TEST-956
def test_database_rejects_duplicate_recovery_hash(
    user,
):
    generate_recovery_codes(user=user)

    recovery = TwoFactorRecoveryCode.objects.filter(
        user=user
    ).first()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorRecoveryCode.objects.create(
                user=user,
                code_hash=recovery.code_hash,
            )


# TEST-957
def test_database_rejects_duplicate_action_proof(
    rf,
    user,
):
    request = create_request(rf, user)

    proof = create_action_proof(request)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorActionProof.objects.create(
                challenge=proof.challenge,
                action=ACTION,
                expires_at=(
                    timezone.now()
                    + timedelta(minutes=5)
                ),
            )


# TEST-958
def test_database_rejects_expired_proof_consumption(
    rf,
    user,
):
    request = create_request(rf, user)

    proof = create_action_proof(request)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorActionProof.objects.filter(
                pk=proof.pk
            ).update(
                consumed_at=proof.expires_at
            )


# TEST-959
def test_database_rejects_invalid_proof_action(
    rf,
    user,
):
    request = create_request(rf, user)

    proof = create_action_proof(request)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TwoFactorActionProof.objects.filter(
                pk=proof.pk
            ).update(
                action="invalid"
            )


# TEST-960
def test_transaction_rollback_restores_otp(
    user,
):
    challenge = issue(user)

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            assert consume(user, challenge)

            raise RuntimeError(
                "Simulated transaction failure."
            )

    challenge.refresh_from_db()

    assert challenge.used_at is None

    assert consume(user, challenge)


# TEST-961
def test_transaction_rollback_restores_recovery_code(
    user,
):
    codes = generate_recovery_codes(user=user)

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            assert consume_recovery_code(
                user=user,
                code=codes[0],
            )

            raise RuntimeError(
                "Simulated transaction failure."
            )

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    )


# TEST-962
def test_transaction_rollback_restores_action_proof(
    rf,
    user,
):
    request = create_request(rf, user)

    proof = create_action_proof(request)

    original = deepcopy(
        request.session[STEP_UP_PROOF_KEY]
    )

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            assert consume_step_up_proof(
                request=request,
                action=ACTION,
            )

            raise RuntimeError(
                "Simulated transaction failure."
            )

    proof.refresh_from_db()

    assert proof.consumed_at is None

    request.session[STEP_UP_PROOF_KEY] = original

    assert consume_step_up_proof(
        request=request,
        action=ACTION,
    )
