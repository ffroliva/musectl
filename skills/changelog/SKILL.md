---
name: changelog
description: Use to see what is unreleased in musectl and whether the changelog covers it.
---

# changelog

1. `git fetch --tags origin`, then `git describe --tags --abbrev=0 origin/develop` names the last tag.
2. `git log --oneline <tag>..origin/develop`.
3. Read `[Unreleased]` in `CHANGELOG.md` and every section newer than that tag: a version can
   have a section and no tag.
4. Report the version bump it calls for, and every user-visible change with no entry. Entries
   say what changes for a user, not how.
