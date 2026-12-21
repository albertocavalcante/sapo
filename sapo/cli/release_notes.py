"""Where to read the Artifactory release notes.

JFrog publishes release notes for self-managed versions only to signed-in
customers, so sapo cannot fetch them. `CHANGES_URL` is JFrog's explanation.
"""

RELEASE_NOTES_URL = (
    "https://docs.jfrog.com/auth-release-info/docs/artifactory-self-managed-releases"
)
ADVISORIES_URL = "https://docs.jfrog.com/release-info/docs/jfrog-security-advisories"
CHANGES_URL = "https://docs.jfrog.com/release-info/docs/changes-to-jfrog-release-notes"


def release_notes_help(version: str) -> str:
    """Explain, as plain text, where to read the notes for a version."""
    return (
        f"sapo cannot show the release notes for Artifactory {version}: "
        "JFrog now requires a login to read them.\n"
        f"Release notes (MyJFrog or Support Portal login): {RELEASE_NOTES_URL}\n"
        f"Security advisories (public): {ADVISORIES_URL}\n"
        f"About this change: {CHANGES_URL}"
    )
