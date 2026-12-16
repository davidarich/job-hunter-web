"""What an app connected to the JSON API through OAuth may be allowed to do.

Each API route needs one of these (api/auth.py). The text says what a scope
allows, as the consent page and the API tokens page show it. Tokens made on
the API tokens page aren't limited by scopes.
"""

SCOPES: dict[str, str] = {
    "profile:read": "see your name and email address",
    "application-context:read": (
        "see your profile, resume and application context, to fill in and "
        "answer job applications for you"
    ),
    "context:read": "see your context notes",
    "context:write": "add and change your context notes",
    "jobs:read": "see your jobs",
    "jobs:create": "add jobs",
    "jobs:update": "change your jobs, including their status",
    "jobs:sync": (
        "keep jobs imported from other sites up to date, replacing your edits "
        "to their posting details"
    ),
    "companies:read": "see the companies",
    "companies:write": "add and change companies, if you're staff",
    "skills:read": "see the skills list",
    "skills:write": "add and change skills, if you're staff",
}


def describe(scopes: list[str]) -> list[str]:
    """What `scopes` allow, in SCOPES' order."""
    return [text for scope, text in SCOPES.items() if scope in scopes]
