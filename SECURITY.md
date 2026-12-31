# Reporting a security issue

If a report reveals private data or a way to affect someone else's installation, **do not post the details, an affected report, or a credential in a public issue or pull request**.

1. Check the repository's **Security → Advisories** tab. If GitHub offers **Report a vulnerability**, use that private form.
2. If the private form is not available, open a public issue containing only a request for a private reporting channel. Wait for a maintainer to provide one before sending details.
3. Include the affected version or commit, operating system, feature, expected boundary, observed effect, and whether the data came from a queue file, a verification run, a workflow, or an imported report. Use a small, fictional example and remove credentials, private paths, and customer data. Do not test against anyone else's repository or runner.

A suspected security problem is **not a task to defer for a future model**. Do not put sensitive reports in the public example queue. If a token was exposed, revoke it through its issuer instead of relying on deleting the report or rewriting a commit.

See [Security model](docs/security-model.md) for the boundaries of a verification run and the meaning of evidence.
