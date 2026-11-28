"""A small Jira REST client for the flaky-test issues, on the standard library.

``TESTO_ISSUES=jira`` makes :mod:`qasight.services.flaky_issues` file its issues here
instead of GitHub: one issue per flaky test, closed (moved to a "done" status) once
the test is stable, and reopened (moved back to a "to do" status) if it flips again.
It speaks the same small interface as :class:`~qasight.services.github_issues.GitHubClient`;
Jira's numeric issue id stands in for the GitHub issue number.

Settings, all from the environment:

* ``JIRA_URL``: ``https://acme.atlassian.net`` or a Jira Server / Data Center URL;
* ``JIRA_EMAIL`` + ``JIRA_API_TOKEN`` (Jira Cloud, basic auth), or ``JIRA_TOKEN``
  alone (a Server / Data Center personal access token, bearer auth);
* ``JIRA_PROJECT``: the project key the issues go in (``PAY``);
* ``JIRA_ISSUE_TYPE``: default ``Bug``.

Issues are found again by label (``TESTO_ISSUES_LABELS``, default ``flaky-test``) and
by QASight's marker line in the description. Every failure is a
:class:`~qasight.services.github_issues.GitHubError` (the pass's one error type) whose
message never holds the token.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from qasight.services.github_issues import GitHubError, Opener

_TIMEOUT_S = 10.0
_MAX_RESULTS = 100
_USER_AGENT = "qasight-flaky-issues"
# Status categories Jira itself defines: "new" (to do), "indeterminate", "done".
_DONE, _TODO = "done", "new"


class JiraSettingsError(ValueError):
    """A setting is missing; the message names it."""


class JiraClient:
    def __init__(
        self,
        *,
        url: str,
        project: str,
        email: str = "",
        api_token: str = "",
        token: str = "",
        issue_type: str = "Bug",
        timeout: float = _TIMEOUT_S,
        opener: Opener | None = None,
    ) -> None:
        self.repository = project  # what flaky_issues prints as "where"
        self._base = url.rstrip("/")
        self._project = project
        self._issue_type = issue_type or "Bug"
        if token:
            self._auth = f"Bearer {token}"
        elif email and api_token:
            pair = base64.b64encode(f"{email}:{api_token}".encode()).decode("ascii")
            self._auth = f"Basic {pair}"
        else:
            self._auth = ""
        self._timeout = timeout
        self._open = opener or urllib.request.urlopen

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> JiraClient:
        env = os.environ if env is None else env

        def get(name: str) -> str:
            return (env.get(name) or "").strip()

        missing = [n for n in ("JIRA_URL", "JIRA_PROJECT") if not get(n)]
        if not get("JIRA_TOKEN") and not (get("JIRA_EMAIL") and get("JIRA_API_TOKEN")):
            missing.append("JIRA_EMAIL and JIRA_API_TOKEN (or JIRA_TOKEN)")
        if missing:
            raise JiraSettingsError(f"TESTO_ISSUES=jira needs {', '.join(missing)}")
        return cls(
            url=get("JIRA_URL"),
            project=get("JIRA_PROJECT"),
            email=get("JIRA_EMAIL"),
            api_token=get("JIRA_API_TOKEN"),
            token=get("JIRA_TOKEN"),
            issue_type=get("JIRA_ISSUE_TYPE") or "Bug",
        )

    # -- HTTP ---------------------------------------------------------------------------

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(  # noqa: S310 - the URL is the configured Jira
            f"{self._base}{path}",
            data=data,
            method=method,
            headers={
                "Accept": "application/json",
                **({"Authorization": self._auth} if self._auth else {}),
                "User-Agent": _USER_AGENT,
                **({"Content-Type": "application/json"} if data is not None else {}),
            },
        )
        try:
            with self._open(req, timeout=self._timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                payload = json.loads(exc.read() or b"{}")
                detail = "; ".join(payload.get("errorMessages") or []) or json.dumps(
                    payload.get("errors") or ""
                )
            except (ValueError, AttributeError, OSError):
                pass
            raise GitHubError(
                f"Jira answered HTTP {exc.code} to {method} {path.split('?')[0]}"
                + (f": {str(detail)[:200]}" if detail and detail != '""' else ""),
                status=exc.code,
            ) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise GitHubError(f"Jira unreachable ({type(exc).__name__})") from None
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            raise GitHubError(f"Jira sent a response that is not JSON to {method}") from None

    # -- the issues interface -----------------------------------------------------------

    def _as_issue(self, raw: dict[str, Any]) -> dict[str, Any]:
        fields = raw.get("fields") or {}
        key = str(raw.get("key") or "")
        return {
            "number": int(raw.get("id") or 0),
            "key": key,
            "title": str(fields.get("summary") or ""),
            "body": str(fields.get("description") or ""),
            "html_url": f"{self._base}/browse/{key}" if key else None,
        }

    def _search(self, jql: str) -> list[dict[str, Any]]:
        body = {"jql": jql, "maxResults": _MAX_RESULTS, "fields": ["summary", "description"]}
        try:
            out = self._request("POST", "/rest/api/2/search", body)
        except GitHubError as exc:
            if exc.status not in (404, 410):
                raise
            # Jira Cloud retired /search for /search/jql.
            out = self._request("POST", "/rest/api/3/search/jql", body)
        issues = (out or {}).get("issues") if isinstance(out, dict) else None
        return [self._as_issue(i) for i in issues or [] if isinstance(i, dict)]

    def _jql(self, labels: tuple[str, ...], done: bool) -> str:
        parts = [f'project = "{self._project}"']
        parts += [f'labels = "{label}"' for label in labels]
        parts.append("statusCategory = Done" if done else "statusCategory != Done")
        return " AND ".join(parts) + " ORDER BY updated DESC"

    def list_open_issues(self, *, labels: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        return self._search(self._jql(labels, done=False))

    def list_closed_issues(self, *, labels: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        return self._search(self._jql(labels, done=True))

    def create_issue(
        self,
        *,
        title: str,
        body: str,
        labels: tuple[str, ...] = (),
        assignees: tuple[str, ...] = (),  # GitHub logins; Jira users differ, so unused
    ) -> dict[str, Any]:
        payload = {
            "fields": {
                "project": {"key": self._project},
                "summary": title[:255],
                "description": body,
                "issuetype": {"name": self._issue_type},
                "labels": [label.replace(" ", "-") for label in labels],
            }
        }
        out = self._request("POST", "/rest/api/2/issue", payload)
        made = out if isinstance(out, dict) else {}
        return {
            "number": int(made.get("id") or 0),
            "key": made.get("key"),
            "title": title,
            "body": body,
            "html_url": f"{self._base}/browse/{made.get('key')}" if made.get("key") else None,
        }

    def comment(self, number: int, body: str) -> None:
        self._request("POST", f"/rest/api/2/issue/{quote(str(number))}/comment", {"body": body})

    def _transition(self, number: int, category: str) -> None:
        out = self._request("GET", f"/rest/api/2/issue/{quote(str(number))}/transitions")
        transitions = (out or {}).get("transitions") if isinstance(out, dict) else None
        for t in transitions or []:
            to = (t.get("to") or {}).get("statusCategory") or {}
            if str(to.get("key") or "").lower() == category:
                self._request(
                    "POST",
                    f"/rest/api/2/issue/{quote(str(number))}/transitions",
                    {"transition": {"id": str(t.get("id"))}},
                )
                return
        raise GitHubError(f"Jira issue {number} has no transition to a '{category}' status")

    def close(self, number: int) -> None:
        self._transition(number, _DONE)

    def reopen(self, number: int) -> None:
        self._transition(number, _TODO)
