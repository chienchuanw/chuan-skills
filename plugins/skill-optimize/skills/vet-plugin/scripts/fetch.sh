#!/usr/bin/env bash
# Fetch one commit of an untrusted repository without running anything from it, for /vet-plugin.
#
# Usage: fetch.sh <url> <new-directory> [commit]     (default: the tip of the default branch)
# Prints the full SHA that was checked out.
#
# Symlinks are checked out as plain files, so nothing in the clone can point outside it.
# Submodules and Git LFS objects are not downloaded; scan.py reports both.
set -euo pipefail

die() { echo "fetch.sh: $1" >&2; exit 2; }

[ $# -ge 2 ] || die "usage: fetch.sh <url> <new-directory> [commit]"
url=$1 dest=$2 commit=${3-HEAD}

LC_ALL=C
# The URL may come from another repository, so allow no shell or terminal syntax in it.
case $url in *[!A-Za-z0-9._~/:@%+-]*) die "unexpected characters in the URL" ;; esac
case $url in https://* | git@*) ;; *) die "only https:// and git@ URLs are accepted: $url" ;; esac
case $commit in "" | -*) die "not a commit: '$commit'" ;; esac
[ ! -e "$dest" ] || die "already exists: $dest"

export GIT_LFS_SKIP_SMUDGE=1 GIT_TERMINAL_PROMPT=0
trap 'rm -rf -- "$dest"' ERR # only ever the directory created on the next line
git init -q -- "$dest"
git -C "$dest" config core.symlinks false
git -C "$dest" config core.hooksPath /dev/null
git -C "$dest" fetch -q --depth 1 --no-tags --no-recurse-submodules -- "$url" "$commit"
git -C "$dest" checkout -q --detach FETCH_HEAD
git -C "$dest" rev-parse HEAD
