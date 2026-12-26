# Publish one project to three GitHub repositories

Use this checklist for **one named project at a time**. Fetch from the office repository and publish the same branch to the office, team and personal repositories. Each destination gets the commit history leading to that branch, including files deleted in later commits.

## 1. Identify the project and get approval

Ask the project owner **“Is your personal account approved to receive this specific repository, including its complete branch history?”** Record the answer privately. Stop if permission is missing. A previous project's approval does not carry over.

Run the following in PowerShell from the chosen checkout. Verify the folder, branch, latest commit, office address and author identity. Keep the output private if a URL contains credentials.

```powershell
git rev-parse --show-toplevel
git remote -v
git branch --show-current
git status
git log -1 --oneline
git config --show-origin --get user.name
git config --show-origin --get user.email
git worktree list
git config --get-all remote.origin.pushurl
```

Git worktrees share repository configuration. Confirm which checkout holds the approved release. Protect unfinished edits in other folders. A remote can be current even when the local branch called `main` is behind.

## 2. Create the two destinations

1. Sign in through GitHub's browser. Keep the office repository as `origin`.
2. Under the team owner, [create an empty private repository](https://github.com/new) with the same name. Leave the README, license and ignore file unselected.
3. Under **Settings → Collaborators → Add people**, invite the office username. A personal repository collaborator has write access. For an organization, grant Write for this repository.
4. Repeat under the approved personal owner. Adding that account as a collaborator on the team copy alone leaves you with only two destinations.
5. Have the office account holder accept both invitations. Check the owner, privacy, write permission and empty branch list for each destination. A 404 can indicate missing access. Use GitHub's own sign-in, never a password or token pasted into a URL, script or chat.

## 3. Review the files and history

Run these checks from the **release checkout** before publishing. Install [Gitleaks](https://github.com/gitleaks/gitleaks/releases) from its official release if needed. Keep reports and screenshots outside the project.

```powershell
git rev-parse --is-shallow-repository
git status --short --untracked-files=all
git diff --cached --stat
git ls-files
git log HEAD --name-only --format= | Sort-Object -Unique
git shortlog -sne HEAD
gitleaks git --log-opts="--all" --redact=100 .
```

- Use a full history. Inspect the intended commit, older versions, author and co-author details, sample images, embedded media, EXIF, job folders, logs, exports, addresses and model inputs. A credential scanner cannot identify visitor portraits.
- Check that local credentials and visitor records are ignored **and absent from tracked history**. Adding an ignore rule leaves previously committed files in older commits.
- Make any approved documentation changes, commit only the intended files and repeat the checks on the final commit. Show the owner a redacted summary. Stop for any unexpected material. If a credential was exposed, arrange revocation with the owner. Never rewrite history as part of this procedure.

## 4. Configure only this repository

The example assumes HTTPS, a remote named `origin`, a clean release branch and an existing office `main`. Replace all six placeholders. The script stops if the project differs or explicit push URLs already exist. Review existing settings separately before changing them.

```powershell
$project = '<repository-name>'
$office = '<office-login>'
$team = '<team-owner>'
$personal = '<approved-personal-owner>'
$author = '<commit-name>'
$email = '<office-noreply-email>'
if ("$project $office $team $personal $author $email" -match '[<>]') { throw 'Fill in the project details first.' }
$urls = @($office, $team, $personal) | ForEach-Object { "https://github.com/$_/$project.git" }
if (($urls | Sort-Object -Unique).Count -ne 3) { throw 'Check the three owners.' }
if ((git remote get-url origin) -ne $urls[0]) { throw 'Unexpected office origin.' }
if (git config --get-all remote.origin.pushurl) { throw 'Review existing push URLs.' }
$branch = git branch --show-current
if (!$branch -or (git status --porcelain)) { throw 'Choose a clean release branch.' }
$ErrorActionPreference = 'Stop'
function Invoke-ProjectGit {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw 'Git stopped. Review the last command before continuing.' }
}
Invoke-ProjectGit fetch origin main
Invoke-ProjectGit merge-base --is-ancestor FETCH_HEAD HEAD
foreach ($target in $urls[1..2]) {
    $refs = Invoke-ProjectGit ls-remote $target
    if ($refs) { throw 'Destination contains refs. Check its history first.' }
}
Invoke-ProjectGit config --local user.name $author
Invoke-ProjectGit config --local user.email $email
Invoke-ProjectGit config --local credential.https://github.com.username $office
Invoke-ProjectGit branch --set-upstream-to=origin/main $branch
Invoke-ProjectGit config --local push.default upstream
foreach ($url in $urls) { Invoke-ProjectGit config --local --add remote.origin.pushurl $url }
git remote -v
git status -sb
git rev-parse HEAD
```

Expect one office fetch address and three push addresses. Listing the office address explicitly keeps it in the push list. New commits use the local identity. Prior commits keep their authors. The settings stay in this local repository and must be configured again in a fresh clone.

## 5. Wait for an explicit yes

Show the destination names, audit findings and exact commit ID. **Wait for the owner's yes before pushing.** Confirm that the current checkout and commit are still the approved ones. Use the following explicit branch mapping for the first release.

```powershell
git push origin HEAD:refs/heads/main
```

For later approved releases, `git push` from the configured release branch follows its upstream to `main` on all three destinations. This also applies to other worktrees using `origin`. Check your branch each time. Push the intended branch only. Never force push, mirror all refs or publish unrelated branches.

## 6. Verify each destination

```powershell
$expected = git rev-parse HEAD
$targets = @(git remote get-url --push --all origin)
if (($targets | Sort-Object -Unique).Count -ne 3) { throw 'Expected three distinct destinations.' }
foreach ($url in $targets) {
    $line = git ls-remote --heads $url refs/heads/main
    if ($LASTEXITCODE -ne 0 -or !$line -or ($line -split '\s+')[0] -ne $expected) {
        throw "Check main on $url before retrying."
    }
    Write-Output "$url $expected"
}
```

Success means all three lines have the same full commit ID. Git contacts the repositories separately. If one rejects the update, the others may already have changed. Recheck each destination and resolve any access problem or divergent history with its owner. Never overwrite competing commits.
