"""Logs carry IDs, never personal data (.claude/rules/gdpr.md): a static guard.

Parses every module under app/ and fails when a logging call passes something
whose name says it is personal data or a secret. Log the ID instead
(`user %d`). A false positive means renaming the variable, or extending
ALLOWED_ATTRIBUTE_OWNERS below with a comment saying why it is safe.
"""

import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
LOGGER_NAMES = {"log", "logger", "logging"}

# Names and attributes that hold personal data or secrets.
FORBIDDEN = {
    "username", "mail", "email", "firstname", "lastname", "phone", "birth_date",
    "nc_username", "login_name", "password", "app_password", "token", "jti",
    "access_token", "refresh_token", "message", "body", "to", "subject",
    "title", "description",
}
# `.name` is personal on a user (`user.name`), harmless elsewhere (`poller.name`).
PERSON_OBJECTS = {"user", "current_user", "member", "body", "target", "account"}


def _offenders(node: ast.AST) -> list[str]:
    found = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in FORBIDDEN:
            found.append(sub.id)
        elif isinstance(sub, ast.Attribute):
            if sub.attr in FORBIDDEN:
                found.append(ast.unparse(sub))
            elif (
                sub.attr == "name"
                and isinstance(sub.value, ast.Name)
                and sub.value.id in PERSON_OBJECTS
            ):
                found.append(ast.unparse(sub))
    return found


def _log_calls(tree: ast.AST):
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in LOG_METHODS
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in LOGGER_NAMES
        ):
            yield node


def test_no_log_call_passes_personal_data():
    problems = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for call in _log_calls(tree):
            # The format string itself is a literal; only the arguments carry data.
            for arg in [*call.args[1:], *(k.value for k in call.keywords)]:
                for name in _offenders(arg):
                    rel = path.relative_to(APP.parent)
                    problems.append(f"{rel}:{call.lineno} logs {name}")
    assert not problems, "Log IDs, not personal data:\n" + "\n".join(problems)


def test_the_guard_catches_what_it_should():
    bad = ast.parse(
        'log.info("x %s", user.username)\n'
        'log.warning("y %s %s", body.mail, current_user.name)\n'
        'logger.error("z", extra={"to": to})\n'
    )
    good = ast.parse(
        'log.info("x %d", user.id)\n'
        'log.warning("poller %s", poller.name)\n'
        'log.error("%s", type(e).__name__)\n'
    )

    def flagged(call) -> bool:
        args = [*call.args[1:], *(k.value for k in call.keywords)]
        return any(_offenders(a) for a in args)

    assert all(flagged(c) for c in _log_calls(bad))
    assert len(list(_log_calls(bad))) == 3
    assert not any(flagged(c) for c in _log_calls(good))
