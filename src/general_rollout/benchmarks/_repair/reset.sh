# Run only inside a fresh disposable guest, before binding any model tools.
# Keep the tracked file list (including ignored-but-tracked files), never the old index.
set -euo pipefail
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
test "$(git rev-parse --show-toplevel)" = "$(pwd -P)"
test -d .git && test ! -L .git || exit 1
test "$(git rev-parse --git-common-dir)" = .git
test -z "$(find . -mindepth 2 -name .git -print -quit)"
git diff --quiet HEAD
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
tree=$(git rev-parse HEAD^{tree})
git ls-files --stage -z > "$scratch/index"
# Keep uninitialized gitlinks as entries, never copy or fetch a nested checkout.
while IFS= read -r -d '' entry; do
    path=${entry#*$'\t'}
    if [[ $entry = '160000 '* ]]; then
        test ! -L "$path"
        if test -e "$path"; then
            test -d "$path"
            test -z "$(find "./$path" -mindepth 1 -print -quit)"
        fi
        printf '%s\0' "$entry" >> "$scratch/gitlinks"
    else
        printf '%s\0' "$path" >> "$scratch/files"
    fi
done < "$scratch/index"
rm -rf -- .git
git init -q --template= -b main
git config core.logAllRefUpdates false
git config user.name Evaluator
git config user.email evaluator@localhost
if test -s "$scratch/files"; then
    git --literal-pathspecs add -f --pathspec-from-file="$scratch/files" --pathspec-file-nul
fi
if test -s "$scratch/gitlinks"; then
    git update-index -z --index-info < "$scratch/gitlinks"
fi
test "$(git write-tree)" = "$tree"
export GIT_AUTHOR_DATE=2000-01-01T00:00:00Z GIT_COMMITTER_DATE=2000-01-01T00:00:00Z
git commit -qm baseline
test -z "$(git remote)"
test "$(git rev-list --count --all)" = 1
test ! -e .git/logs
test -z "$(git tag)"
