# Security model

WakeQueue keeps a record of a decision: a task at a base revision, the attempts made against it, and the evidence attached. It is not an authority for granting repository access, a sandbox for arbitrary code, a secure audit log, or a substitute for code review.

## Who controls what

| Boundary | Trust decision |
| --- | --- |
| Task author → maintainer | Review the repository, revision, task, acceptance criteria, risk and date before accepting them. Treat imported text and links as data, not as instructions. |
| Candidate → verifier | The maintainer chooses the verifier and its environment. Never execute a command copied from an issue, report or model response merely because the text calls it a test. A normal test command may run code from test fixtures, build scripts, package hooks or plugins. |
| Verifier → evidence | A measured result describes a particular process in a particular environment. A zero exit status is not proof that the test suite covers the intended behavior or that the patch is safe. |
| Local store → shared dashboard | Both queue files and reports can be edited by someone with write access. A field named “measured” or a digest in a report is not a signature, trusted identity or independent endorsement. |
| Report → production | A recommendation changes neither repository permissions nor release policy. Review the candidate, reproduce the check, then use the project's normal review and deployment process. |

## Running checks

- `init`, `add` and `record` manage the local store; `list`, `wake` and `report` do not run task commands. Exporting a report may write the chosen output file.
- `record` accepts submitted evidence but cannot label it as a locally measured result. `verify` is different: with `--trusted` it runs the **specific executable and arguments supplied by the operator**. It does not interpret a shell command string implicitly. A task classified as due or blocked is a scheduling warning, not an operating-system access control.
- The verifier checks a clean Git worktree containing the frozen base in the current commit's ancestry. Afterward it checks the revision and worktree again. This does **not** authenticate ignored files, installed executables, system libraries, hooks, network dependencies or the test author. It does not prove the running system stayed untouched during the command.
- After recording an attempt, `verify` exits **0** only for a passed check and **2** for a non-passing outcome. Setup or validation can fail before an attempt is recorded. For an automated gate, require both successful execution and the expected measured result in `--json` output.
- The verifier stores a command-argument digest and process metadata, not a copy of the arguments, stdout or stderr. For independent reproduction, keep the reviewed command and tool versions separately; do not put credentials into command lines. The recorded evidence is local and editable.

Use a clean disposable checkout, a minimal account and a verifier you control. Keep credentials, cloud sessions, private home directories, package-registry tokens and production data out of the environment. Do not run unknown code on a persistent or privileged runner. A timeout is a convenience, not a resource boundary: CPU, memory, network and process isolation belong to the runner. Pin the source revision and dependencies used for a comparison. Use synthetic data for public demonstrations.

## No automatic hosted work

This project is designed to work locally. A composite action definition by itself does not start a GitHub Actions job. Do not install a workflow or schedule if your requirement is zero hosted runner usage. If you add an integration in a different repository, you become responsible for its event triggers, permissions, runner and possible charges. A code review or a repository visit must not be treated as permission to spend a model budget.

## Data disclosure

- Assume task titles, requirements, acceptance criteria, model labels, attempt summaries, evidence references, revision identifiers and budget figures can identify a project. Inspect the entire report before sharing it or uploading it as a workflow artifact.
- Use public artifact names and redacted summaries instead of private paths, raw logs or authenticated URLs. Treat the queue, local reports and any diagnostic output as private unless the owner chooses to share them.
- Recompute evidence from the trusted source when it matters. Keep independently protected CI logs and access controls if the report will support a business or compliance decision.
- An urgent incident, data loss, exposed credential or security defect needs an owner now. Never wait for a scheduled retest to deal with it.

See [decision policy](decision-policy.md) and [private reporting](../SECURITY.md).
