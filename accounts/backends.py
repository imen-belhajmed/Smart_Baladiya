from django.contrib.auth.backends import ModelBackend


class ForumAccountLockBackend(ModelBackend):
    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False

        from Forum_Events.permissions import is_forum_account_locked

        return not is_forum_account_locked(user)
