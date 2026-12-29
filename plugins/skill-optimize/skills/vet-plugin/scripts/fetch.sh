#!/usr/bin/env bash
# Fetch one commit of an untrusted repository without running anything from it, for /vet-plugin.
#
# Usage: fetch.sh <url> <new-directory> [commit]     (default: the tip of the default branch)
# Prints the full SHA that was checked out.
#
# Symlinks are checked out as plain files, so nothing in the clone can point outside it.
# Submodules and Git LFS objects are not downloaded; scan.py reports submodules.
set -euo pipefail

die() { echo "fetch.sh: $1" >&2; exit 2; }

[ $# -ge 2 ] || die "usage: fetch.sh <url> <new-directory> [commit]"
url=$1 dest=$2 commit=${3:-HEAD}

case $url in https://* | git@*) ;; *) die "only https:// and git@ URLs are accepted: $url" ;; esac
case $commit in -*) die "not a commit: $commit" ;; esac
[ ! -e "$dest" ] || die "already exists: $dest"

export GIT_LFS_SKIP_SMUDGE=1 GIT_TERMINAL_PROMPT=0
git clone -q --no-checkout --no-recurse-submodules --filter=blob:none \
  -c core.symlinks=false -c core.hooksPath=/dev/null -- "$url" "$dest"
git -C "$dest" fetch -q origin "$commit"
git -C "$dest" checkout -q --detach FETCH_HEAD
git -C "$dest" rev-parse HEAD
