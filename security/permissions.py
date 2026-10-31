"""JARVIS permission and action approval rules."""

PAYMENT_ACTIONS = {
    "make_payment",
    "transfer_money",
    "purchase",
}

FILE_ACTIONS = {
    "create_file",
    "create_folder",
    "edit_file",
    "delete_file",
    "delete_folder",
    "share_file",
    "share_folder",
}


def requires_confirmation(action, explicit_user_command=False):
    """
    Decide whether an action requires additional confirmation.

    File actions are allowed when explicitly requested by the user.
    Payment actions always require separate confirmation.
    """

    action = str(action).strip().lower()

    if action in PAYMENT_ACTIONS:
        return True

    if action in FILE_ACTIONS:
        return not explicit_user_command

    # Unknown or sensitive actions require confirmation by default.
    return True


def can_execute(action, explicit_user_command=False,
                payment_confirmed=False):

    action = str(action).strip().lower()

    if action in PAYMENT_ACTIONS:
        return payment_confirmed

    if action in FILE_ACTIONS:
        return explicit_user_command

    return False
