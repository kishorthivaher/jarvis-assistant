"""JARVIS permission management foundation."""


class JarvisPermissions:

    def requires_confirmation(self, action):
        sensitive_actions = {
            "send_email",
            "delete_file",
            "share_data",
            "make_payment",
            "change_account_settings"
        }

        return action in sensitive_actions
