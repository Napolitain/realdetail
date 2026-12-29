# realdetail Instructions

This policy applies to this repository, which was created from `template-python`.
Keep these instructions aligned with the README, hooks, build configuration and CI.

## Safety and Privacy Policy

These rules override every feature request in this repository:

- Photos, reports and built sites are private. Never commit them, and never publish anything
  but the output of `realdetail site`, after the user agreed to that publication.
- `src/realdetail/site.py` copies only values that it names. Do not replace that list with a
  list of exceptions, and do not weaken its checks.
- Tests use made-up photos only.
- Reach a Sony camera only through `cdb`, whose Camera Safety Policy applies in full. On
  phones, only operate the camera app and list or copy photos. The only photos that may be
  deleted there are those that `realdetail shoot` took, by the checks of
  `src/realdetail/teardown.py`. Do not weaken these checks, and with any doubt keep the photo.
  Anything else is deleted only if the user asks for it.
- `profiles/` is public: no serial numbers, names, places, private paths or screenshots in it.

## Vocabulary

In every reply, teach the user the standard terminology and domain-specific
vocabulary relevant to the task. When the user describes something informally,
give its accepted name so they can look it up and discuss it. At first use,
expand abbreviations and explain each term in plain language using the current
work as context. Distinguish project-specific names from widely used terms.

## Working Policy

Read `README.md`, the relevant source, build configuration, hooks and CI before
editing. Inspect the branch and worktree; preserve unrelated user changes and
keep the work focused on the requested outcome. Finish implementation,
verification and documentation together.

Prefer small, clear changes that fit the existing design. Keep entry points thin,
put reusable behavior in testable modules, and refactor excessive complexity
instead of suppressing checks. Do not weaken warnings, type checks, safety rules,
coverage thresholds or tests to make a change pass. Review every autofix,
especially fixes that can change behavior.

Use the latest stable compatible languages, runtimes, tools and dependencies when
selecting or upgrading them. Verify choices against current primary sources and
document compatibility constraints. Respect the existing pinned environment for
routine work; keep dependency upgrades intentional and include the relevant lock
files. Clarify consequential library choices or missing constraints with the user
before adopting them.

Read `docs/decision.md` before proposing a change of method, website or project setup. Add new
decisions of the owner there: what, why and confidence. Do not fill in a reason or a confidence
that was not given or clearly implied; ask.

## Gotcha: Measuring Code Exists Twice

Some measuring code of this repository also exists in [cdb](https://github.com/Napolitain/cdb), in `.claude/skills/camera-check/scripts/`.
This is on purpose, but a bug fixed in one is still there in the other. When you change one of
these files, look at its counterpart, and make the same fix there or say why it does not apply:

| cdb | realdetail | What |
|---|---|---|
| `sharpness.py` | `sharpness.py` | edges, MTF50 |
| `chart.py` | `chart.py` | drawing and finding the chart |
| `phone.py`, `check.py` | `raw.py` | reading RAW files and EXIF |
| `analysis.py`, `extras.py` | `faults.py` | fringes, distortion, dark corners |

The copies are not identical: realdetail has types, more paper sizes and the outdoor board. Port
the fix by hand instead of copying the file, and run the checks of both repositories. Name the
commit of the other repository in the commit message.

`tests/test_same_as_cdb.py` measures the same made-up photos with both copies, and fails if the
results differ. It uses the version of cdb in the submodule, so after a fix in cdb, update that
with `git submodule update --remote cdb`. Do not loosen the test to make it pass.

## Verification Policy

Use the repository's existing build, lint and test commands. Add meaningful
regression tests for bug fixes and cover new behavior, boundaries and failure
paths. Prefer observable behavior over tests that duplicate implementation.
Use the existing property and mutation testing tools where they help validate
invariants or expose weak assertions.

Run focused checks while iterating. Before committing code, run the repository's pre-commit and pre-push gates and the relevant build, including the
release build when compilation, packaging or performance is affected. Review
autofixes and rerun affected checks after the final edit. Run configured manual
mutation checks when changing critical logic or assessing test quality.

For documentation-only changes, verify commands and paths against the actual
configuration, check formatting and links, and run hooks on the changed files.
Hooks configured to always run still apply. Do not add artificial tests or run
unrelated builds merely to validate prose. Changes to executable examples,
configuration or build instructions may require the corresponding commands.

All required checks must pass before committing. If a required check cannot run,
report the blocker and leave the affected work uncommitted unless the user
explicitly accepts that verification gap. Record exact commands, results and
limitations; distinguish static review, local tests, builds, CI and runtime proof.
Never report an unrun check as passing.

## Performance Policy

Treat performance as part of design, alongside correctness and maintainability.
Consider algorithmic cost, allocations, data layout, I/O, concurrency, dependency
weight and build cost. Prefer efficient supported options, but justify tradeoffs
with evidence and avoid speculative complexity.

Before optimization, establish the workload, baseline and success metric. Clarify
missing latency, throughput, memory, startup or resource constraints with the user
when they affect the approach. Profile to identify the bottleneck, then compare
baseline and candidate on representative inputs using the same toolchain,
dependencies, flags and environment.

Use optimized production builds for performance measurements and test their
correctness. Keep debug, coverage and instrumentation overhead out of the final
comparison. Use repeated runs and appropriate warmups; record variability, relevant
tail latency, peak memory, output size and build cost. Preserve reproducible
commands and results, and report regressions as well as gains. A greeting or
pipeline smoke test is not evidence of an application speedup.

Keep profile-guided optimization optional. Separate training inputs from evaluation
inputs, regenerate profiles after relevant source/toolchain/workload changes, and
check the final optimized artifact. Use only modes supported by this repository.
Retain the baseline when gains are within noise or violate agreed constraints.
Respect host resource limits and run competing benchmarks or profiling builds
serially.

## Commit Message Policy

Create git commits automatically as work reaches coherent checkpoints unless the
user explicitly asks not to commit, the worktree contains user-owned changes that
cannot be safely separated, or verification has not reached a reasonable commit
point. Keep commits as granular as practical: one commit per independently
reviewable feature, fix, test, documentation update, refactor, performance change,
build change, CI change, chore or revert. Do not mix unrelated concerns to reduce
commit count, or split a behavior change from the tests, documentation and
generated artifacts needed to understand and verify it. Every commit must pass
the required checks and tests described above before it is made.

Every commit must use a Conventional Commits subject and a highly descriptive
body. Use the type matching the change: `feat`, `fix`, `test`, `docs`,
`refactor`, `perf`, `build`, `ci`, `chore` or `revert`. The body is mandatory:
commit descriptions are the durable audit trail and are used for internal logging.

Every commit body and pull request description must use the following four
labels exactly as written, in this order. Start each section on a new line and
fill it with details specific to the change.

```text
What: Describe what changed in this commit or pull request.

Why: Explain the problem or need that motivated the change.

How: Explain how the change was implemented.

Result: State the observed outcome. Include before-and-after behavior or
verification results where relevant, and identify anything still unverified.
```

Use specific evidence such as affected options, issue numbers and generated files.
Avoid vague subjects such as `fix`, `update` or `changes`, bodies that merely
repeat the subject, and unsupported verification claims. A future reader must be
able to understand the task, motivation and implementation from the commit alone.

## Build and Test Commands

Run commands from this repository's root. Use uv with the committed dependency
lock; `nix develop --command "$SHELL"` supplies an optional environment.

```sh
uv sync --locked
prek run -a
prek run -a --hook-stage pre-push
uv build
```

Use `uv run --frozen pytest` for focused tests. Hooks run Ruff formatting/linting,
ty and pytest with branch coverage and an 80% coverage gate. Review unsafe Ruff
fixes and ty autofixes for behavior changes. Keep implementation in `src/realdetail/`
and tests in `tests/`; Hypothesis properties run with pytest. Preserve Ruff's
cyclomatic complexity limit of 10 and strict typing: every parameter and return value
is annotated without `Any` (Ruff `ANN`), and every ty rule is an error. Target Python 3.15 consistently
in `.python-version`, `requires-python`, Ruff and the optional Nix shell. Retain the
`PTH`, `C4` and stable `FURB` lint families for pathlib, comprehension and idiomatic
standard-library suggestions; preview rules are not enabled.

Run `prek run --hook-stage manual mutmut --all-files` for mutation testing when
applicable. Use `tools/mutation.py` through the hook so survivors fail the check;
account for mutmut's decorated-function limitation when interpreting results.

## Performance Guidance

Measure representative application work with a fixed interpreter and dependencies.
Profile before changing algorithms, allocations or I/O. `uv build` creates a
distribution; this project has no application PGO, AutoFDO or Propeller build.
Interpreter optimization and native extensions require a separately validated
workflow. Coverage output is not optimization training data.
