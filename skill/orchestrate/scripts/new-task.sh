#!/bin/bash
# Set up one orchestrated Codex task: worktree, branch, handoff folder, prompt skeleton.
# Usage: new-task.sh REPO SLUG [BASE_BRANCH]
# Never deletes or overwrites anything; refuses if any target exists.
set -euo pipefail

# ORCHESTRATE_CODES is for tests only; the Codex wrappers enforce the real tree.
CODES=${ORCHESTRATE_CODES:-{{CODES}}}
GIT=(/usr/bin/git -c core.hooksPath=/dev/null)

die() { printf 'new-task: %s\n' "$*" >&2; exit 2; }

[[ $# == 2 || $# == 3 ]] || die 'usage: new-task.sh REPO SLUG [BASE_BRANCH]'
repo_arg=$1 slug=$2 base=${3:-}
[[ $slug =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || die 'slug must be lowercase letters, digits and -, at most 40 characters'

codes=$(realpath -e -- "$CODES") || die "codes tree is unavailable: $CODES"
repo=$(realpath -e -- "$repo_arg") || die "repo is unavailable: $repo_arg"
[[ $repo == "$codes/"* ]] || die "repo must be under $codes"

# Must be a main checkout (not a linked worktree), at its top level.
top=$("${GIT[@]}" -C "$repo" rev-parse --path-format=absolute --show-toplevel) || die 'not a git repository'
git_dir=$("${GIT[@]}" -C "$repo" rev-parse --path-format=absolute --git-dir)
common=$("${GIT[@]}" -C "$repo" rev-parse --path-format=absolute --git-common-dir)
[[ $top == "$repo" ]] || die "give the repo's top level: $top"
[[ $git_dir == "$repo/.git" && $common == "$repo/.git" ]] || die 'repo must be a main checkout with .git inside it'

if [[ -z $base ]]; then
    base=$("${GIT[@]}" -C "$repo" symbolic-ref --short -q HEAD) || die 'HEAD is detached; give BASE_BRANCH'
fi
base_sha=$("${GIT[@]}" -C "$repo" rev-parse --verify --end-of-options "refs/heads/$base^{commit}" 2>/dev/null) \
    || die "base branch not found: $base"

task="$(date +%Y%m%d)-$slug"
branch="codex/$slug"
worktree="$repo/.worktrees/$task"
key=${repo#"$codes/"}
handoff="$codes/.agent-handoff/${key//\//__}-$task"

[[ -d $codes/.agent-handoff && ! -L $codes/.agent-handoff ]] || die "handoff root is missing: $codes/.agent-handoff"
! "${GIT[@]}" -C "$repo" show-ref --verify --quiet "refs/heads/$branch" || die "branch already exists: $branch"
[[ ! -e $worktree && ! -L $worktree ]] || die "worktree already exists: $worktree"
[[ ! -e $handoff && ! -L $handoff ]] || die "handoff folder already exists: $handoff"

exclude="$repo/.git/info/exclude"
if ! { [[ -f $exclude ]] && grep -qxF '.worktrees/' "$exclude"; }; then
    mkdir -p -- "$repo/.git/info"
    printf '.worktrees/\n' >> "$exclude"
    printf 'new-task: added .worktrees/ to %s\n' "$exclude" >&2
fi

"${GIT[@]}" -C "$repo" worktree add --quiet -b "$branch" "$worktree" "$base_sha"
mkdir -- "$handoff"
cat > "$handoff/prompt.md" <<EOF
## Goal

## Context
Task $task in $key: branch $branch from $base ($base_sha).
Files to read first:
Notes copied into this folder:

## Constraints
Files this task may touch:
Environment (conda env Python by full path, PYTHONPATH):

## How to test

## Done when
EOF

if [[ -n $("${GIT[@]}" -C "$repo" status --porcelain --untracked-files=no) ]]; then
    printf 'new-task: NOTE: the main checkout has uncommitted changes; they are not in the worktree.\n' >&2
fi
printf 'Task:      %s\nBranch:    %s (from %s, %s)\nWorktree:  %s\nHandoff:   %s\nPrompt:    %s\n' \
    "$task" "$branch" "$base" "$base_sha" "$worktree" "$handoff" "$handoff/prompt.md"
